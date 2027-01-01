from injection_model import Routine, ModuleInjection, contains_kind, issue, normalized, type_text
from injection_nodes import MEMBERS, selector_index
from parser_ast import Node, ParseIssue

# SEP-123 loan checks. A value of a resource is borrowed by the functions
# that receive it. Only uses that cannot keep a reference are accepted;
# everything else is refused, so no loan can outlive its release. A function
# or class is checked from its own body, in the module that declares it.

export const SCALARS = ['bool', 'string', 'int8', 'int32', 'int64', 'byte', 'char', 'float32', 'float64', 'complex']
const FILE_METHODS = ['read_text', 'read_line', 'read_bytes', 'write', 'write_line', 'write_bytes', 'flush']
const LIST_METHODS = ['len', 'append', 'get', 'contains', 'pop', 'set']

# A Task that holds a loan must have ended before the release. That holds for
# an `await` of a function without `finally`: a cancelled one runs no code of
# its own any more.
fn finishes(declared: Node, awaited: bool) -> bool:
    let mode = declared.children.get(0).value
    if mode == '++' or mode == '+pure+':
        return true
    return awaited and contains_kind(declared.children.get(2), ['FinallyClause']) is not Node

fn plain(routine: Routine, awaited: bool) -> bool:
    if routine.resource() or not finishes(routine.node, awaited):
        return false
    for statement in routine.statements():
        if contains_kind(statement, ['YieldStatement', 'YieldFromStatement']) is Node:
            return false
    return true

export class Loans:
    # The module being lowered and those that it imports, directly or not.
    units: map[string, ModuleInjection]
    unit: ModuleInjection
    checked: set[string] = {}
    # The local functions of the body being walked that can be trusted.
    closures: set[string] = {}
    # The positions of the expressions that an `await` takes.
    awaited: set[string] = {}
    # Where the loan being checked begins and ends.
    pub boundary: string = ''

    fn new(units: map[string, ModuleInjection], unit: ModuleInjection):
        self.units = units
        self.unit = unit

    pub fn independent(self, annotation: Node, aliases: map[string, Node]) -> bool:
        return type_text(annotation, aliases) in SCALARS

    # Checks every use of the parameter `name` of `routine`. `views` allows
    # the hand off of a resource provider to yield the value itself.
    pub fn check(self, routine: Routine, name: string, views: bool) -> Result[None, ParseIssue]:
        let key = `{routine.id()}.{name}.{views}`
        if not self.checked.add(key):
            return Ok(None)
        for parameter in routine.parameters():
            if parameter.value != name:
                continue
            let annotation = parameter.children.get(0)
            if annotation.kind == 'Unannotated':
                return Err(self.escape(name, parameter))
            if self.independent(annotation, routine.aliases):
                return Ok(None)
            let kind = type_text(annotation, routine.aliases)
            let outer = self.unit
            self.unit := self.units.get(routine.owner) ?? outer
            let closures = self.closures
            self.closures := {}
            for statement in routine.statements():
                try self.statement(statement, routine, name, kind, views)
            self.closures := closures
            self.unit := outer
        return Ok(None)

    fn escape(self, name: string, at: Node) -> ParseIssue:
        let kept = 'Only copy data out of it; the compiler refuses every use that it cannot prove'
        return issue(`Borrowed resource '{name}' may outlive its release`, at.token, help=`{self.boundary}{kept}`,
                     code='E0441')

    # A list or set of scalars hands out copies, never a reference into it.
    fn copies(self, kind: string) -> bool:
        for scalar in SCALARS:
            if kind == `list[{scalar}]` or kind == `set[{scalar}]`:
                return true
        return false

    fn statement(self, node: Node, routine: Routine, name: string, kind: string,
                 views: bool) -> Result[None, ParseIssue]:
        if views and node.kind == 'YieldStatement':
            let value = node.children.get(0)
            if value.kind == 'Identifier' and value.value == name:
                return Ok(None)
        if node.kind == 'ForStatement':
            let iterable = node.children.get(1)
            if iterable.kind == 'Identifier' and iterable.value == name and self.copies(kind):
                for index in 0..node.children.len():
                    if index != 1:
                        try self.statement(node.children.get(index), routine, name, kind, views)
                return Ok(None)
        return self.walk(node, routine, name, kind, views)

    fn walk(self, node: Node, routine: Routine, name: string, kind: string, views: bool) -> Result[None, ParseIssue]:
        if node.kind == 'AwaitExpression':
            self.awaited.add(self.place(node.children.get(0)))
        if node.kind == 'FunctionDeclaration':
            return self.closure(node, routine, name, kind)
        if node.kind == 'LambdaExpression':
            if self.names(node, name):
                return Err(self.escape(name, node))
            return Ok(None)
        if node.kind == 'ClassMemberAccess' and node.value == name:
            return self.method(node, routine, name, kind, views)
        if node.kind in MEMBERS:
            return self.member(node, routine, name, kind, views, 0)
        if node.kind == 'PipeExpression':
            return self.piped(node, routine, name, kind, views)
        if node.kind == 'CallExpression' and node.value != name:
            return self.call(node, node.value, routine, name, kind, views, 0)
        if node.kind == 'IndexExpression' and self.copies(kind):
            let target = node.children.get(0)
            if target.kind == 'Identifier' and target.value == name:
                return self.walk(node.children.get(1), routine, name, kind, views)
        if node.value == name and node.kind not in ['StringLiteral', 'NamedArgument', 'TypeAnnotation']:
            return Err(self.escape(name, node))
        for child in node.children:
            try self.statement(child, routine, name, kind, views)
        return Ok(None)

    fn place(self, node: Node) -> string:
        return `{self.unit.name}:{node.token.line}:{node.token.column}`

    fn names(self, node: Node, name: string) -> bool:
        if node.value == name and node.kind not in ['StringLiteral', 'NamedArgument', 'TypeAnnotation']:
            return true
        for child in node.children:
            if self.names(child, name):
                return true
        return false

    # A local function can borrow what it captures if every use of it is a
    # direct call: then it ends before the body that declares it.
    fn closure(self, node: Node, routine: Routine, name: string, kind: string) -> Result[None, ParseIssue]:
        if not self.names(node, name):
            return Ok(None)
        let declared = normalized(node)
        if declared.children.get(0).value != '++' or self.referenced(routine.node, node.value):
            return Err(self.escape(name, node))
        for parameter in declared.children.get(0).children:
            if parameter.value == name:
                return Ok(None)
        for statement in declared.children.get(2).children:
            if statement.kind in ['ReturnStatement', 'YieldStatement'] and self.names(statement, name):
                try self.walk(statement, routine, name, kind, false)
                continue
            try self.statement(statement, routine, name, kind, false)
        self.closures.add(node.value)
        return Ok(None)

    # Whether `name` is used as a value, not only called.
    fn referenced(self, node: Node, name: string) -> bool:
        if node.kind == 'Identifier' and node.value == name:
            return true
        for child in node.children:
            if self.referenced(child, name):
                return true
        return false

    fn method(self, node: Node, routine: Routine, name: string, kind: string,
              views: bool) -> Result[None, ParseIssue]:
        if node.children.len() != 1:
            return Err(self.escape(name, node))
        let member = node.children.get(0)
        # The standard `File` is known by its listed methods, not by its body.
        let file = self.unit.standard_file and kind == 'File' and member.value in FILE_METHODS
        let declared = self.unit.classes.get(kind)
        if declared is Node and not file:
            return self.class_use(declared, node, routine, name, kind, views)
        let list_call = self.copies(kind) and member.value in LIST_METHODS
        if member.kind != 'CallExpression' or not (file or list_call):
            return Err(self.escape(name, node))
        for argument in member.children:
            try self.walk(argument, routine, name, kind, views)
        return Ok(None)

    # A method borrows `self` as a function borrows a parameter. A field of a
    # class or record can be used if it only hands out copies.
    fn class_use(self, declared: Node, node: Node, routine: Routine, name: string, kind: string,
                 views: bool) -> Result[None, ParseIssue]:
        let member = node.children.get(0)
        let owner = self.units.get(self.unit.class_owners.get(kind) ?? '') ?? self.unit
        for entry in declared.children:
            if entry.value != member.value:
                continue
            if entry.kind == 'ClassMethod' and member.kind == 'CallExpression':
                if not finishes(normalized(entry.children.get(1)), self.awaited.contains(self.place(node))):
                    return Err(self.escape(name, node))
                let outer = self.unit
                self.unit := owner
                try self.check_method(entry.children.get(1), routine, kind, node)
                self.unit := outer
                for argument in member.children:
                    try self.walk(argument, routine, name, kind, views)
                return Ok(None)
            if entry.kind in ['ClassAttribute', 'RecordField'] and member.kind == 'ClassMemberAccess':
                let field = type_text(entry.children.get(0), owner.aliases)
                if member.children.len() == 0 and field in SCALARS:
                    return Ok(None)
                if member.children.len() == 1 and self.copies(field):
                    let used = member.children.get(0)
                    if used.kind == 'CallExpression' and used.value in LIST_METHODS:
                        for argument in used.children:
                            try self.walk(argument, routine, name, kind, views)
                        return Ok(None)
        return Err(self.escape(name, node))

    fn check_method(self, method: Node, routine: Routine, kind: string, at: Node) -> Result[None, ParseIssue]:
        let declared = normalized(method)
        let parameters = declared.children.get(0).children
        if parameters.len() == 0 or parameters.get(0).value != 'self':
            return Err(self.escape(at.value, at))
        if not self.checked.add(`{self.unit.name}::{kind}.{method.value}.self`):
            return Ok(None)
        for statement in declared.children.get(2).children:
            try self.statement(statement, routine, 'self', kind, false)
        return Ok(None)

    # `x |> f(a)` is `f(x, a)`. With a placeholder the place of `x` is not known.
    fn piped(self, node: Node, routine: Routine, name: string, kind: string,
             views: bool) -> Result[None, ParseIssue]:
        try self.statement(node.children.get(0), routine, name, kind, views)
        let stage = node.children.get(1)
        if stage.kind == 'CallExpression' and stage.value != name:
            let shift = self.names(stage, '_') ? -1 : 1
            return self.call(stage, stage.value, routine, name, kind, views, shift)
        if stage.kind in MEMBERS and stage.value != name:
            return self.member(stage, routine, name, kind, views, self.names(stage, '_') ? -1 : 1)
        return self.statement(stage, routine, name, kind, views)

    # A method or a qualified function. A method can keep its arguments, and
    # which method runs is not known here, so it takes no loan.
    fn member(self, node: Node, routine: Routine, name: string, kind: string, views: bool,
              shift: int64) -> Result[None, ParseIssue]:
        let index = selector_index(node)
        for position in 0..node.children.len():
            if position != index:
                try self.statement(node.children.get(position), routine, name, kind, views)
        if index >= node.children.len():
            return Ok(None)
        let selected = node.children.get(index)
        if selected.kind == 'CallExpression':
            let written = `{node.value}.{selected.value}`
            if node.kind == 'ClassMemberAccess' and self.unit.visible.get(written) is Routine and not self.unit.locals.contains(node.value):
                return self.call(selected, written, routine, name, kind, views, shift)
            for argument in selected.children:
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                if value.kind == 'Identifier' and value.value == name:
                    return Err(self.escape(name, value))
                try self.walk(argument, routine, name, kind, views)
            return Ok(None)
        return self.statement(selected, routine, name, kind, views)

    # A function borrows its argument if its own body does. `shift` counts the
    # piped value that comes before the written arguments, -1 if not known.
    fn call(self, node: Node, target_name: string, routine: Routine, name: string, kind: string, views: bool,
            shift: int64) -> Result[None, ParseIssue]:
        let callee = self.unit.visible.get(target_name)
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            let named = argument.kind == 'NamedArgument'
            let value = named ? argument.children.get(0) : argument
            if value.kind != 'Identifier' or value.value != name:
                try self.walk(argument, routine, name, kind, views)
                continue
            # Printing an object can run one of its methods, so only copies.
            if target_name == 'print' and self.copies(kind):
                continue
            # A local value of the same name, a task or a generator is not this function.
            if callee is not Routine or self.unit.locals.contains(target_name) or not plain(callee, self.awaited.contains(self.place(node))):
                return Err(self.escape(name, value))
            # Positional arguments skip the injected parameters.
            let open: list[string] = []
            for parameter in callee.parameters():
                if not callee.bindings.contains(parameter.value):
                    open.append(parameter.value)
            let target = ''
            if named:
                target := argument.value
            else if shift >= 0 and index + shift < open.len():
                target := open.get(index + shift)
            if target == '':
                return Err(self.escape(name, value))
            try self.check(callee, target, false)
        return Ok(None)
