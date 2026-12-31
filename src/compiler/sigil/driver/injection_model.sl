from lexer_core import Token
from parser_ast import Node, ParseIssue

# SEP-123: the module's providers, injected functions and their graph.
# A provider is named by its function. Only functions of one module are
# supported; the other forms are refused with a diagnostic.

export class Routine:
    pub name: string
    pub node: Node
    pub marker: Option[Token] = None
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

export fn issue(message: string, token: Token, help: string = '') -> ParseIssue:
    return ParseIssue { message: message, token: token, help: help }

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

fn provider_name(expression: Node) -> Option[string]:
    if expression.kind == 'Identifier':
        return expression.value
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
                if value.kind == 'ClassMemberAccess':
                    return Err(issue('Providers of another module are not implemented yet', value.token))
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

fn provided_type(routine: Routine) -> Node:
    let provided = routine.provided
    if provided is Node:
        return provided
    return routine.returned() ?? Node('TypeAnnotation', 'NONE', routine.node.token, [])

fn visit(routines: map[string, Routine], aliases: map[string, Node], name: string, path: list[string],
         done: set[string], order: list[string], at: Token) -> Result[None, ParseIssue]:
    if done.contains(name):
        return Ok(None)
    if name in path:
        path.append(name)
        let chain = ' -> '.join(path)
        return Err(issue(`Injection cycle: {chain}`, at))
    let found = routines.get(name)
    if found is not Routine:
        return Err(issue(`'{name}' is not a function of this module`, at,
                         help='Providers of another module are not implemented yet'))
    path.append(name)
    for parameter in found.parameters():
        let bound = found.bindings.get(parameter.value)
        if bound is not string:
            return Err(issue(`Parameter '{parameter.value}' of provider '{name}' has no injection binding`, at))
        try visit(routines, aliases, bound ?? '', path, done, order, found.marker ?? at)
    let _ = path.pop()
    done.add(name)
    order.append(name)
    return Ok(None)

# The providers that a call needs, dependencies first, without the edges
# of the parameters that the caller supplies.
export fn plan(routines: map[string, Routine], aliases: map[string, Node], consumer: Routine,
               supplied: set[string]) -> Result[list[string], ParseIssue]:
    let done: set[string] = {}
    let order: list[string] = []
    let at = consumer.marker ?? consumer.node.token
    for parameter in consumer.roots:
        if not supplied.contains(parameter):
            let path = [consumer.name]
            try visit(routines, aliases, consumer.bindings.get(parameter) ?? '', path, done, order, at)
    return Ok(order)

# Every edge is checked, also the ones that a caller overrides.
export fn check_edges(routines: map[string, Routine], aliases: map[string, Node],
                      consumer: Routine) -> Result[None, ParseIssue]:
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
            let provider = consumer.bindings.get(parameter.value) ?? ''
            let found = routines.get(provider)
            if found is not Routine:
                return Err(issue(`'{provider}' is not a function of this module`, at,
                                 help='Providers of another module are not implemented yet'))
            let offered = provided_type(found)
            if offered.value == 'NONE' or offered.value == 'None':
                return Err(issue(`Provider '{provider}' provides no value`, at))
            let wanted = parameter.children.get(0)
            if wanted.kind == 'Unannotated' or type_text(wanted, aliases) != type_text(offered, aliases):
                let given = type_text(offered, aliases)
                return Err(issue(`Provider '{provider}' provides {given}, not the type of '{parameter.value}'`, parameter.token))
        else if has_default:
            let used = mentions(parameter.children.get(1), injected)
            if used is Node:
                return Err(issue(`A default cannot read the injected parameter '{used.value}'`, used.token))
    for parameter in consumer.roots:
        if not declared.contains(parameter):
            return Err(issue(`'{consumer.name}' has no parameter '{parameter}'`, at))
    let _ = try plan(routines, aliases, consumer, {})
    return Ok(None)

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
