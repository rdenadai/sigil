from lexer_core import Token
from parser_ast import Node, ParseIssue

# SEP-123: providers, injected functions and their graph. A provider is one
# function of one module: its declaration identity is that pair, so two
# aliases of an import are one node.

export class Routine:
    pub name: string
    pub node: Node
    pub owner: string = ''
    # The aliases of the module that declares it.
    pub aliases: map[string, Node] = {}
    # Parameter name to provider, resolved in the module that declares it.
    pub links: map[string, Routine] = {}
    pub marker: Option[Token] = None
    # A `test` declaration: the runner handles what its providers raise.
    pub test: bool = false
    pub exported: bool = false
    # Parameter name to provider name, in the order of the attribute.
    pub bindings: map[string, string] = {}
    pub roots: list[string] = []
    pub provided: Option[Node] = None
    pub error: Option[Node] = None

    fn new(name: string, node: Node):
        self.name = name
        self.node = node

    pub fn parameters(self) -> list[Node]:
        return self.node.children.get(0).children

    pub fn statements(self) -> list[Node]:
        return self.node.children.get(2).children

    pub fn returned(self) -> Option[Node]:
        let annotations = self.node.children.get(1).children
        if annotations.len() == 0:
            return None
        return annotations.get(0)

    pub fn resource(self) -> bool:
        return self.provided is Node

    pub fn mode(self) -> string:
        return self.node.children.get(0).value

    # Whether it is `async`.
    pub fn waits(self) -> bool:
        return self.mode().starts_with('async')

    pub fn provided_scalar(self) -> bool:
        let text = type_text(self.provided_type(), self.aliases)
        return text in ['bool', 'string', 'int8', 'int32', 'int64', 'byte', 'char', 'float32', 'float64', 'complex']

    pub fn id(self) -> string:
        return `{self.owner}::{self.name}`

    # A name that no program can write, the same in every module.
    pub fn hidden(self, part: string) -> string:
        let owner = self.owner == '$entry' ? 'main' : self.owner
        return `.inject.{owner}.{self.name}.{part}`

    pub fn provided_type(self) -> Node:
        let provided = self.provided
        if provided is Node:
            return provided
        return self.returned() ?? Node('TypeAnnotation', 'NONE', self.node.token, [])

# What a module offers to the injections of the modules that import it.
export class ModuleInjection:
    pub name: string
    pub routines: map[string, Routine] = {}
    pub exports: set[string] = {}
    # What its bodies can name: its own functions and the imported ones.
    pub visible: map[string, Routine] = {}
    pub aliases: map[string, Node] = {}
    # Classes and records whose methods and fields are known, with the module
    # that declares each.
    pub classes: map[string, Node] = {}
    pub class_owners: map[string, string] = {}
    # The methods of every class of the module, by name.
    pub methods: map[string, list[Node]] = {}
    # Module values that are not plain copies.
    pub globals: set[string] = {}
    # The names that the bodies of the module bind.
    pub locals: set[string] = {}
    # Only the `File` of the standard module has known methods.
    pub standard_file: bool = false

    fn new(name: string):
        self.name = name

# E0439 is the injection graph and its declarations, E0440 a failure that a
# consumer cannot return, E0441 a loan that may outlive its release.
export fn issue(message: string, token: Token, help: string = '', code: string = 'E0439') -> ParseIssue:
    return ParseIssue { message: message, token: token, help: help, code: code }

export fn normalized(node: Node) -> Node:
    if node.children.len() != 0 and node.children.get(0).kind == 'Parameters':
        return node
    let at = node.token
    return Node(node.kind, node.value, at, [
        Node('Parameters', '++', at, []),
        Node('ReturnType', '', at, []),
        Node('Block', '', at, node.children),
        Node('TypeParameters', '', at, []),
        Node('EffectList', '', at, []),
    ])

const BUILTIN_KINDS = ['BYTE', 'CHAR', 'INT8', 'INT32', 'INT64', 'FLOAT32', 'FLOAT64', 'COMPLEX', 'BOOL', 'STRING',
                       'LIST', 'MAP', 'SET']

fn type_name(kind: string) -> string:
    return kind in BUILTIN_KINDS ? kind.lower() : kind

export fn type_text(annotation: Node, aliases: map[string, Node], depth: int64 = 0) -> string:
    if annotation.kind == 'GroupedReturnType' and annotation.children.len() == 1:
        return type_text(annotation.children.get(0), aliases, depth)
    if annotation.kind == 'TypeAnnotation' and annotation.children.len() == 0 and depth < 16:
        let target = aliases.get(annotation.value)
        if target is Node:
            return type_text(target, aliases, depth + 1)
    if annotation.children.len() == 0:
        return type_name(annotation.value)
    let parts: list[string] = []
    for child in annotation.children:
        parts.append(type_text(child, aliases, depth))
    let inner = ', '.join(parts)
    return `{type_name(annotation.value)}[{inner}]`

export fn mentions(node: Node, names: set[string]) -> Option[Node]:
    if (node.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression']) and names.contains(node.value):
        return node
    for child in node.children:
        let found = mentions(child, names)
        if found is Node:
            return found
    return None

export fn contains_kind(node: Node, kinds: list[string]) -> Option[Node]:
    if node.kind in kinds:
        return node
    # A `return` of a handler clause leaves the clause, not the function.
    if node.kind in ['FunctionDeclaration', 'LambdaExpression'] or node.kind == 'HandlerClause' and 'ReturnStatement' in kinds:
        return None
    for child in node.children:
        let found = contains_kind(child, kinds)
        if found is Node:
            return found
    return None

# `db` of this module or of `from storage import db`, or `storage.db`.
fn provider_name(expression: Node) -> Option[string]:
    if expression.kind == 'Identifier':
        return expression.value
    if expression.kind == 'ClassMemberAccess' and expression.children.len() == 1:
        let member = expression.children.get(0)
        if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
            return `{expression.value}.{member.value}`
    return None

# Reads `@inject(a, b=provider)` into the routine.
export fn read_bindings(routine: Routine, attribute: Node, marker: Token) -> Result[None, ParseIssue]:
    let form = '@inject takes bindings: @inject(name) or @inject(name=provider)'
    if attribute.kind != 'CallExpression' or attribute.children.len() == 0:
        return Err(issue(form, marker))
    for argument in attribute.children:
        let parameter = argument.value
        let provider = parameter
        if argument.kind == 'NamedArgument':
            let value = argument.children.get(0)
            let named = provider_name(value)
            if named is None:
                    return Err(issue(form, value.token, help='A provider is a function of a module, not a call or a value'))
            provider := named ?? parameter
        else if argument.kind != 'Identifier':
            return Err(issue(form, argument.token))
        if routine.bindings.contains(parameter):
            return Err(issue(`'{parameter}' is injected twice`, argument.token))
        routine.bindings.set(parameter, provider)
        routine.roots.append(parameter)
    routine.marker := marker
    return Ok(None)

fn visit(routine: Routine, path: list[string], seen: set[string], done: set[string], order: list[Routine],
         at: Token) -> Result[None, ParseIssue]:
    let id = routine.id()
    if done.contains(id):
        return Ok(None)
    if seen.contains(id):
        path.append(routine.name)
        let chain = ' -> '.join(path)
        return Err(issue(`Injection cycle: {chain}`, at))
    seen.add(id)
    path.append(routine.name)
    for parameter in routine.parameters():
        let found = routine.links.get(parameter.value)
        if found is not Routine:
            return Err(issue(`Parameter '{parameter.value}' of provider '{routine.name}' has no injection binding`, at))
        try visit(found, path, seen, done, order, routine.marker ?? at)
    let _ = path.pop()
    let _ = seen.remove(id)
    done.add(id)
    order.append(routine)
    return Ok(None)

# The providers that a call needs, dependencies first, without the edges
# of the parameters that the caller supplies.
export fn plan(consumer: Routine, supplied: set[string]) -> Result[list[Routine], ParseIssue]:
    let done: set[string] = {}
    let order: list[Routine] = []
    let at = consumer.marker ?? consumer.node.token
    for parameter in consumer.roots:
        let found = consumer.links.get(parameter)
        if found is Routine and not supplied.contains(parameter):
            let path = [consumer.name]
            let seen: set[string] = {}
            seen.add(consumer.id())
            try visit(found, path, seen, done, order, at)
    return Ok(order)

# Every edge is checked, also the ones that a caller overrides.
export fn check_edges(consumer: Routine) -> Result[None, ParseIssue]:
    let at = consumer.marker ?? consumer.node.token
    let injected: set[string] = {}
    for parameter in consumer.roots:
        injected.add(parameter)
    let declared: set[string] = {}
    for parameter in consumer.parameters():
        declared.add(parameter.value)
        let has_default = parameter.children.len() > 1
        if injected.contains(parameter.value):
            if has_default:
                return Err(issue(`Injected parameter '{parameter.value}' cannot have a default`, parameter.token))
            let found = consumer.links.get(parameter.value)
            if found is not Routine:
                return Err(issue(`'{parameter.value}' has no provider`, at))
            let offered = found.provided_type()
            if offered.value == 'NONE' or offered.value == 'None':
                return Err(issue(`Provider '{found.name}' provides no value`, at))
            let wanted = parameter.children.get(0)
            let given = type_text(offered, found.aliases)
            if wanted.kind == 'Unannotated' or type_text(wanted, consumer.aliases) != given:
                return Err(issue(`Provider '{found.name}' provides {given}, not the type of '{parameter.value}'`, parameter.token))
        else if has_default:
            let used = mentions(parameter.children.get(1), injected)
            if used is Node:
                return Err(issue(`A default cannot read the injected parameter '{used.value}'`, used.token))
    for parameter in consumer.roots:
        if not declared.contains(parameter):
            return Err(issue(`'{consumer.name}' has no parameter '{parameter}'`, at))
    let _ = try plan(consumer, {})
    return Ok(None)

# When the release awaits, what the first await of the setup acquired can owe
# it, however it is kept: by a declaration, an assignment or not at all. A
# cancel at a later suspension, or an early exit, would lose it, so none can
# follow before the handoff.
fn check_handoff(routine: Routine, handoff: int64) -> Result[None, ParseIssue]:
    let statements = routine.statements()
    let released: list[Node] = []
    for index in (handoff + 1)..statements.len():
        collect_kind(statements.get(index), 'AwaitExpression', released)
    if released.len() == 0:
        return Ok(None)
    let acquired = false
    let kept = 'The value of an await'
    for index in 0..handoff:
        let statement = statements.get(index)
        let awaits: list[Node] = []
        collect_kind(statement, 'AwaitExpression', awaits)
        let leaving: Option[Node] = None
        if acquired:
            leaving := contains_kind(statement, ['AwaitExpression', 'TryExpression', 'ReturnStatement'])
        else if awaits.len() > 1:
            leaving := awaits.get(1)
        else if awaits.len() == 1:
            leaving := leaving_beside(statement)
        if leaving is Node:
            let text = `{kept} must reach 'yield' before another await or early exit`
            return Err(issue(text, leaving.token, help='Split the setup into two providers'))
        if not acquired and awaits.len() != 0:
            acquired := true
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration'] and statement.value != '_':
                kept := `'{statement.value}'`
    return Ok(None)

# A `try` or `return` of the statement that acquires, other than the `try` of
# the await itself.
fn leaving_beside(node: Node) -> Option[Node]:
    if node.kind == 'ReturnStatement':
        return node
    if node.kind == 'TryExpression' and node.children.get(0).kind != 'AwaitExpression':
        return node
    for child in node.children:
        let found = leaving_beside(child)
        if found is Node:
            return found
    return None

fn collect_kind(node: Node, kind: string, found: list[Node]) -> None:
    if node.kind == kind:
        found.append(node)
    for child in node.children:
        collect_kind(child, kind, found)

export fn check_resource(routine: Routine) -> Result[None, ParseIssue]:
    let at = routine.node.token
    let name = routine.name
    let yields: list[int64] = []
    let statements = routine.statements()
    for index in 0..statements.len():
        let statement = statements.get(index)
        if statement.kind == 'YieldStatement':
            yields.append(index)
            continue
        let nested = contains_kind(statement, ['YieldStatement', 'YieldFromStatement'])
        if nested is Node:
            return Err(issue(`Provider '{name}' must hand off with one 'yield' at the top level of its body`, nested.token))
    if yields.len() != 1:
        return Err(issue(`Provider '{name}' must have exactly one top-level 'yield'`, at))
    try check_handoff(routine, yields.get(0))
    for index in 0..statements.len():
        let statement = statements.get(index)
        # A `try` of a Resource[T] must be handled locally: the check of the
        # provider on its own, which returns nothing, rejects any other.
        if routine.error is None:
            let leaving = contains_kind(statement, ['ReturnStatement'])
            if leaving is Node:
                return Err(issue(`Provider '{name}' cannot return: success ends after the 'yield'`, leaving.token,
                                 help='Handle the failure in a nested function, or declare Resource[T, E]'))
        else:
            try check_returns(statement, name)
    return Ok(None)

fn check_returns(node: Node, name: string) -> Result[None, ParseIssue]:
    if node.kind in ['FunctionDeclaration', 'LambdaExpression', 'HandlerClause']:
        return Ok(None)
    if node.kind == 'ReturnStatement':
        let value = node.children.get(0, node)
        if node.children.len() != 1 or value.kind != 'CallExpression' or value.value != 'Err':
            return Err(issue(`Provider '{name}' can only return Err(...); success ends after the 'yield'`, node.token))
    for child in node.children:
        try check_returns(child, name)
    return Ok(None)
