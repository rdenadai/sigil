from injection_model import Routine, contains_kind, issue, normalized, type_text
from parser_ast import Node, ParseIssue

# SEP-123 loan checks. A value of a resource is borrowed by the functions
# that receive it. Only uses that cannot keep a reference are accepted;
# everything else is refused, so no loan can outlive its release.

const SCALARS = ['bool', 'string', 'int8', 'int32', 'int64', 'byte', 'char', 'float32', 'float64', 'complex']
const FILE_METHODS = ['read_text', 'read_line', 'read_bytes', 'write', 'write_line', 'write_bytes', 'flush']
const LIST_METHODS = ['len', 'append', 'get', 'contains', 'pop', 'set']

fn plain(routine: Routine) -> bool:
    let mode = routine.node.children.get(0).value
    if routine.resource() or (mode != '++' and mode != '+pure+'):
        return false
    for statement in routine.statements():
        if contains_kind(statement, ['YieldStatement', 'YieldFromStatement']) is Node:
            return false
    return true

export class Loans:
    pub routines: map[string, Routine]
    pub aliases: map[string, Node]
    checked: set[string] = {}
    # The classes of the module whose methods have one known body.
    classes: map[string, Node] = {}
    # Only the `File` of the standard module has known methods.
    standard_file: bool = false
    # The names that the bodies of the module bind.
    pub locals: set[string] = {}

    fn new(routines: map[string, Routine], aliases: map[string, Node]):
        self.routines = routines
        self.aliases = aliases

    pub fn collect_classes(self, nodes: list[Node]) -> None:
        let derived: set[string] = {}
        for node in nodes:
            let subject = node.kind == 'ExportDeclaration' and node.value == 'declaration' ? node.children.get(0) : node
            if subject.kind == 'ImportStatement' and subject.value == 'std.files.io':
                for item in subject.children:
                    if item.value == 'File' and item.children.len() == 0:
                        self.standard_file := true
            if subject.kind != 'ClassDeclaration':
                continue
            let parents = subject.children.get(1)
            for parent in parents.children:
                derived.add(parent.value)
            if subject.children.get(0).children.len() == 0 and parents.children.len() == 0 and parents.value == '':
                self.classes.set(subject.value, subject)
        for name in derived:
            let _ = self.classes.remove(name)

    pub fn independent(self, annotation: Node) -> bool:
        return type_text(annotation, self.aliases) in SCALARS

    # Checks every use of the parameter `name` of `routine`. `views` allows
    # the hand off of a resource provider to yield the value itself.
    pub fn check(self, routine: Routine, name: string, views: bool) -> Result[None, ParseIssue]:
        let key = `{routine.name}.{name}.{views}`
        if self.checked.contains(key):
            return Ok(None)
        self.checked.add(key)
        for parameter in routine.parameters():
            if parameter.value != name:
                continue
            if parameter.children.get(0).kind == 'Unannotated':
                return Err(self.escape(name, parameter))
            let annotation = parameter.children.get(0)
            if self.independent(annotation):
                return Ok(None)
            let kind = type_text(annotation, self.aliases)
            for statement in routine.statements():
                try self.statement(statement, name, kind, views)
        return Ok(None)

    fn escape(self, name: string, at: Node) -> ParseIssue:
        return issue(`Borrowed resource '{name}' may outlive its release`, at.token,
                     help='Only copy data out of it; the compiler refuses every use that it cannot prove')

    # A list or set of scalars hands out copies, never a reference into it.
    fn copies(self, kind: string) -> bool:
        for scalar in SCALARS:
            if kind == `list[{scalar}]` or kind == `set[{scalar}]`:
                return true
        return false

    fn statement(self, node: Node, name: string, kind: string, views: bool) -> Result[None, ParseIssue]:
        if views and node.kind == 'YieldStatement':
            let value = node.children.get(0)
            if value.kind == 'Identifier' and value.value == name:
                return Ok(None)
        if node.kind == 'ForStatement':
            let iterable = node.children.get(1)
            if iterable.kind == 'Identifier' and iterable.value == name and self.copies(kind):
                for index in 0..node.children.len():
                    if index != 1:
                        try self.statement(node.children.get(index), name, kind, views)
                return Ok(None)
        return self.walk(node, name, kind, views)

    fn walk(self, node: Node, name: string, kind: string, views: bool) -> Result[None, ParseIssue]:
        if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
            if self.names(node, name):
                return Err(self.escape(name, node))
            return Ok(None)
        if node.kind == 'ClassMemberAccess' and node.value == name:
            return self.method(node, name, kind, views)
        if node.kind == 'CallExpression' and node.value != name:
            return self.call(node, name, kind, views)
        if node.kind == 'IndexExpression' and self.copies(kind):
            let target = node.children.get(0)
            if target.kind == 'Identifier' and target.value == name:
                return self.walk(node.children.get(1), name, kind, views)
        if node.value == name and node.kind not in ['StringLiteral', 'NamedArgument', 'TypeAnnotation']:
            return Err(self.escape(name, node))
        for child in node.children:
            try self.statement(child, name, kind, views)
        return Ok(None)

    fn names(self, node: Node, name: string) -> bool:
        if node.value == name and node.kind not in ['StringLiteral', 'NamedArgument', 'TypeAnnotation']:
            return true
        for child in node.children:
            if self.names(child, name):
                return true
        return false

    fn method(self, node: Node, name: string, kind: string, views: bool) -> Result[None, ParseIssue]:
        if node.children.len() != 1:
            return Err(self.escape(name, node))
        let member = node.children.get(0)
        let declared = self.classes.get(kind)
        if declared is Node:
            return self.class_use(declared, node, name, kind, views)
        let file = self.standard_file and kind == 'File' and member.value in FILE_METHODS
        let list_call = self.copies(kind) and member.value in LIST_METHODS
        if member.kind != 'CallExpression' or not (file or list_call):
            return Err(self.escape(name, node))
        for argument in member.children:
            try self.walk(argument, name, kind, views)
        return Ok(None)

    # A method borrows `self` as a function borrows a parameter. A field can
    # be used if it only hands out copies.
    fn class_use(self, declared: Node, node: Node, name: string, kind: string, views: bool) -> Result[None, ParseIssue]:
        let member = node.children.get(0)
        for entry in declared.children:
            if entry.value != member.value:
                continue
            if entry.kind == 'ClassMethod' and member.kind == 'CallExpression':
                try self.check_method(entry.children.get(1), kind, node)
                for argument in member.children:
                    try self.walk(argument, name, kind, views)
                return Ok(None)
            if entry.kind == 'ClassAttribute' and member.kind == 'ClassMemberAccess':
                let field = type_text(entry.children.get(0), self.aliases)
                if member.children.len() == 0 and field in SCALARS:
                    return Ok(None)
                if member.children.len() == 1 and self.copies(field):
                    let used = member.children.get(0)
                    if used.kind == 'CallExpression' and used.value in LIST_METHODS:
                        for argument in used.children:
                            try self.walk(argument, name, kind, views)
                        return Ok(None)
        return Err(self.escape(name, node))

    fn check_method(self, method: Node, kind: string, at: Node) -> Result[None, ParseIssue]:
        let routine = normalized(method)
        let parameters = routine.children.get(0).children
        if parameters.len() == 0 or parameters.get(0).value != 'self':
            return Err(self.escape(at.value, at))
        let key = `{kind}.{method.value}.self`
        if self.checked.contains(key):
            return Ok(None)
        self.checked.add(key)
        for statement in routine.children.get(2).children:
            try self.statement(statement, 'self', kind, false)
        return Ok(None)

    # A function of the module borrows its argument if its own body does.
    fn call(self, node: Node, name: string, kind: string, views: bool) -> Result[None, ParseIssue]:
        let callee = self.routines.get(node.value)
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            let named = argument.kind == 'NamedArgument'
            let value = named ? argument.children.get(0) : argument
            if value.kind != 'Identifier' or value.value != name:
                try self.walk(argument, name, kind, views)
                continue
            # Printing an object can run one of its methods, so only copies.
            if node.value == 'print' and self.copies(kind):
                continue
            # A local value of the same name, a task or a generator is not this function.
            if callee is not Routine or self.locals.contains(node.value) or not plain(callee):
                return Err(self.escape(name, value))
            # Positional arguments skip the injected parameters.
            let open: list[string] = []
            for parameter in callee.parameters():
                if not callee.bindings.contains(parameter.value):
                    open.append(parameter.value)
            let target = ''
            if named:
                target := argument.value
            else if index < open.len():
                target := open.get(index)
            if target == '':
                return Err(self.escape(name, value))
            try self.check(callee, target, false)
        return Ok(None)
