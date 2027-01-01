# `@parametrize`, `@given` and `@case` on tests (SEP-122), rewritten into ordinary code before
# analysis. `@given` only names generators. A table fixes parameters, which become locals read
# from the row that the runner selects. Beside the test go two hidden tests: one that discovery
# runs, which evaluates every source, and one that runs an explicit case without drawing values.
from injection_model import issue, type_text
from injection_nodes import name_node, type_node, call_node, let_node, fresh_token, unexported
from injection_nodes import routine_node, parameter_node, await_node, WAITING
from lexer_core import Token
from parser_ast import Node, ParseIssue

export const TABLES = 'std.language.test_tables'
# What follows the name of a test in the names of its hidden tests.
export const DISCOVERY = '\u{1}rows'
export const EXPLICIT = '\u{1}case'
const HELPERS = ['sigil_rows_list', 'sigil_rows_map', 'sigil_rows_array', 'sigil_rows_cursor',
                 'sigil_table_row', 'sigil_table_case', 'sigil_table_case_source',
                 'sigil_table_lines', 'sigil_table_write']
const ATTRIBUTES = ['TestParametrize', 'TestGiven', 'TestCase']

# One declaration with attributes, and what they say about its parameters.
class Table:
    pub declaration: Node
    # The `@inject` wrapper, when there is one.
    pub wrapper: Option[Node]
    pub routine: Node
    pub parameters: list[Node]
    pub injected: set[string] = {}
    pub generators: map[string, Node] = {}
    pub fixed: list[Node] = []
    pub generated: list[Node] = []
    pub rows: Option[Node] = None
    pub cases: list[Node] = []
    pub serial: int64 = 1000

    fn new(declaration: Node, wrapper: Option[Node], routine: Node, parameters: list[Node]):
        self.declaration = declaration
        self.wrapper = wrapper
        self.routine = routine
        self.parameters = parameters

    # Annotations are kept by source position, so every generated statement takes its own column.
    pub fn place(self, at: Token) -> Token:
        self.serial += 1
        return fresh_token(at, self.serial)

fn test_of(node: Node) -> Option[Node]:
    let current = node
    loop current.kind == 'Decorator':
        current := current.children.get(1)
    if current.kind != 'TestDeclaration':
        return None
    for child in current.children:
        if child.kind in ATTRIBUTES:
            return current
    return None

fn refers(node: Node, names: set[string]) -> Option[Node]:
    if (node.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression']) and names.contains(node.value):
        return node
    for child in node.children:
        let found = refers(child, names)
        if found is Node:
            return found
    return None

fn awaits(node: Node) -> bool:
    if node.kind == 'AwaitExpression' or node.kind == 'CallExpression' and node.value == 'spawn':
        return true
    if node.kind == 'FunctionDeclaration' or node.kind == 'LambdaExpression':
        return false
    for child in node.children:
        if awaits(child):
            return true
    return false

fn parameter_names(table: Table) -> set[string]:
    let names: set[string] = {}
    for parameter in table.parameters:
        names.add(parameter.value)
    return names

fn independent(table: Table, source: Node) -> Result[None, ParseIssue]:
    let found = refers(source, parameter_names(table))
    if found is Node:
        return Err(issue(`A source is evaluated before the test, so it cannot use the parameter '{found.value}'`, found.token))
    return Ok(None)

fn known(table: Table, name: string, attribute: string, at: Token) -> Result[None, ParseIssue]:
    if not parameter_names(table).contains(name):
        return Err(issue(`@{attribute} names '{name}', which is not a parameter of the test`, at))
    return Ok(None)

fn two_sources(name: string, first: string, second: string, at: Token) -> ParseIssue:
    return issue(`parameter '{name}' has two sources, {first} and {second}`, at)

fn read_given(table: Table, given: Node) -> Result[None, ParseIssue]:
    for binding in given.children:
        let name = binding.value
        try known(table, name, 'given', binding.token)
        if table.injected.contains(name):
            return Err(two_sources(name, '@inject', '@given', binding.token))
        if table.generators.contains(name):
            return Err(two_sources(name, 'a generator', '@given', binding.token))
        table.generators.set(name, binding.children.get(0))
    return Ok(None)

fn read_rows(table: Table, attribute: Node) -> Result[None, ParseIssue]:
    let target = attribute.value
    let source = attribute.children.get(0)
    try independent(table, source)
    if target != '':
        try known(table, target, 'parametrize', attribute.token)
        if table.injected.contains(target):
            return Err(two_sources(target, '@inject', '@parametrize', attribute.token))
        if table.generators.contains(target):
            return Err(two_sources(target, 'a generator', '@parametrize', attribute.token))
    for parameter in table.parameters:
        let name = parameter.value
        if name == target or target == '' and not table.injected.contains(name) and not table.generators.contains(name):
            table.fixed.append(parameter)
    if table.fixed.len() == 0:
        return Err(issue('@parametrize has no parameter left to bind', attribute.token))
    table.rows := source
    return Ok(None)

fn read_table(table: Table) -> Result[None, ParseIssue]:
    let wrapper = table.wrapper
    if wrapper is Node:
        for argument in wrapper.children.get(0).children:
            table.injected.add(argument.value)
    let given: Option[Node] = None
    let parametrize: Option[Node] = None
    let cases: list[Node] = []
    for index in 1..table.declaration.children.len():
        let child = table.declaration.children.get(index)
        match child.kind:
            'TestGenerator' => table.generators.set(child.value, child.children.get(0))
            'TestGiven' => given := child
            'TestParametrize' => parametrize := child
            _ => cases.append(child)
    if given is Node:
        try read_given(table, given)
    if parametrize is Node:
        try read_rows(table, parametrize)
    let fixed: set[string] = {}
    for parameter in table.fixed:
        fixed.add(parameter.value)
    for parameter in table.parameters:
        if not table.injected.contains(parameter.value) and not fixed.contains(parameter.value):
            table.generated.append(parameter)
    if given is Node and table.generated.len() == 0:
        return Err(issue('@given needs a parameter that is generated', given.token))
    for attribute in cases:
        if table.generated.len() == 0:
            return Err(issue('@case needs a parameter that is generated', attribute.token))
        try independent(table, attribute.children.get(0))
        table.cases.append(attribute)
    return Ok(None)

fn annotation_of(parameter: Node) -> Node:
    return parameter.children.get(0)

# `int32` for one parameter and `tuple[...]` for several.
fn item_type(parameters: list[Node], at: Token) -> Node:
    if parameters.len() == 1:
        return annotation_of(parameters.get(0))
    let types: list[Node] = []
    for parameter in parameters:
        types.append(annotation_of(parameter))
    return type_node('TUPLE', at, types)

# `let name: list[T] = source`, typed when the source is a literal, so that its numbers take the
# types of the parameters. The analyzer then picks the function that reads a list or a map.
fn source_rows(table: Table, source: Node, targets: list[Node], name: string, statements: list[Node]) -> Node:
    let at = table.place(source.token)
    let parts: list[Node] = []
    if source.kind == 'ListLiteral':
        parts.append(type_node('LIST', at, [item_type(targets, at)]))
    else if source.kind == 'MapLiteral':
        parts.append(type_node('MAP', at, [type_node('STRING', at), item_type(targets, at)]))
    parts.append(source)
    statements.append(let_node(name, at, parts))
    let used = table.place(source.token)
    return call_node('sigil_table_rows', used, [name_node(name, used)])

# A row is stored frozen. The test gets a copy that it can change, as it can change a generated value.
fn copied(name: string, target: Node, at: Token, statements: list[Node]):
    let copy = Node('ClassMemberAccess', `.{name}`, at, [call_node('clone', at, [])])
    statements.append(let_node(name, at, [annotation_of(target), copy]))

# Declares the parameters from one item: the item itself, or the fields of a tuple of that arity.
fn bind(table: Table, targets: list[Node], item: Node, statements: list[Node]):
    let at = table.place(item.token)
    if targets.len() == 1:
        let target = targets.get(0)
        statements.append(let_node(`.{target.value}`, at, [item]))
        copied(target.value, target, table.place(target.token), statements)
        return
    let names: list[Node] = []
    for target in targets:
        names.append(Node('IdentifierPattern', `.{target.value}`, table.place(target.token), []))
    statements.append(Node('DestructuringDeclaration', '', at, [item, Node('TuplePattern', '', at, names)]))
    for target in targets:
        copied(target.value, target, table.place(target.token), statements)

fn fixed_locals(table: Table) -> list[Node]:
    let statements: list[Node] = []
    let source = table.rows
    if source is Node:
        let rows = source_rows(table, source, table.fixed, '.rows', statements)
        bind(table, table.fixed, call_node('sigil_table_row', rows.token, [rows]), statements)
    return statements

# A test with these parameters and this body, beside the declaration that it comes from.
fn test_like(table: Table, suffix: string, parameters: list[Node], body: list[Node], injected: bool) -> Node:
    let at = table.declaration.token
    let spelled = `{table.declaration.value}{suffix}`
    let routine = table.routine
    let signature = [
        Node('Parameters', routine.children.get(0).value, at, parameters),
        routine.children.get(1),
        Node('Block', '', at, body),
        routine.children.get(3),
        routine.children.get(4),
    ]
    let parts = [Node('FunctionDeclaration', `test '{spelled}'`, routine.token, signature)]
    for parameter in parameters:
        let generator = table.generators.get(parameter.value)
        if generator is Node:
            parts.append(Node('TestGenerator', parameter.value, parameter.token, [generator]))
    let declaration = Node('TestDeclaration', spelled, at, parts)
    let wrapper = table.wrapper
    if not injected or wrapper is not Node:
        return declaration
    # Only the bindings of parameters that the test still has.
    let kept: list[Node] = []
    for argument in wrapper.children.get(0).children:
        for parameter in parameters:
            if parameter.value == argument.value:
                kept.append(argument)
    let attribute = wrapper.children.get(0)
    return Node('Decorator', wrapper.value, wrapper.token,
                [Node(attribute.kind, attribute.value, attribute.token, kept), declaration])

# The parameters of a test that fixtures or generators supply.
fn supplied(table: Table, generated: bool) -> list[Node]:
    let parameters: list[Node] = []
    for parameter in table.parameters:
        if table.injected.contains(parameter.value):
            parameters.append(parameter)
        else if generated:
            for candidate in table.generated:
                if candidate.value == parameter.value:
                    parameters.append(parameter)
    return parameters

fn names_text(targets: list[Node], at: Token) -> Node:
    let names: list[string] = []
    for target in targets:
        names.append(target.value)
    return Node('StringLiteral', ', '.join(names), at, [])

fn discovery(table: Table) -> Node:
    let at = table.declaration.token
    let statements: list[Node] = []
    let sources: list[Node] = []
    let source = table.rows
    if source is Node:
        let rows = source_rows(table, source, table.fixed, '.rows', statements)
        let first = Node('IntegerLiteral', '0', rows.token, [])
        let names = names_text(table.fixed, rows.token)
        sources.append(call_node('sigil_table_lines', rows.token, [rows, first, names]))
    for index in 0..table.cases.len():
        let attribute = table.cases.get(index)
        let rows = source_rows(table, attribute.children.get(0), table.generated, `.cases{index}`, statements)
        let ordinal = Node('IntegerLiteral', `{index + 1}`, table.place(at), [])
        let names = names_text(table.generated, rows.token)
        sources.append(call_node('sigil_table_lines', rows.token, [rows, ordinal, names]))
    let written = table.place(at)
    statements.append(call_node('sigil_table_write', written, [Node('ListLiteral', '', written, sources)]))
    return test_like(table, DISCOVERY, [], statements, false)

# The body as a function of the module.
fn body_function(table: Table, name: string) -> Node:
    let at = table.declaration.token
    let body = table.routine.children.get(2).children
    let mode = '++'
    for statement in body:
        if awaits(statement):
            mode := WAITING
    let parameters: list[Node] = []
    for parameter in table.parameters:
        parameters.append(parameter_node(parameter.value, parameter.token, annotation_of(parameter)))
    return routine_node(name, at, parameters, None, body, mode=mode)

fn body_call(table: Table, body: Node) -> Node:
    let at = table.place(table.declaration.token)
    let arguments: list[Node] = []
    for parameter in table.parameters:
        arguments.append(name_node(parameter.value, table.place(parameter.token)))
    let call = call_node(body.value, at, arguments)
    return body.children.get(0).value == WAITING ? await_node(call) : call

fn explicit_test(table: Table, body: Node) -> Node:
    let statements = fixed_locals(table)
    for index in 0..table.cases.len():
        let attribute = table.cases.get(index)
        let branch: list[Node] = []
        let rows = source_rows(table, attribute.children.get(0), table.generated, `.cases{index}`, branch)
        bind(table, table.generated, call_node('sigil_table_case', rows.token, [rows]), branch)
        branch.append(body_call(table, body))
        let at = table.place(attribute.token)
        let chosen = call_node('sigil_table_case_source', at, [])
        let equals = Token { kind: '==', value: '==', line: at.line, column: at.column, end_column: at.end_column }
        let condition = Node('LogicalExpression', '==', equals, [chosen, Node('IntegerLiteral', `{index + 1}`, at, [])])
        statements.append(Node('ConditionalStatement', '', at,
                               [Node('IfStatement', '', at, [condition, Node('Block', '', at, branch)])]))
    return test_like(table, EXPLICIT, supplied(table, false), statements, true)

fn rewrite(table: Table, lowered: list[Node]) -> Result[None, ParseIssue]:
    try read_table(table)
    let body = table.routine.children.get(2).children
    let statements = fixed_locals(table)
    # The body of a test with rows or cases is a function, which its two tests call and a solver reads.
    if table.rows is Node or table.cases.len() != 0:
        let shared = body_function(table, `.table.{table.declaration.value}.body`)
        lowered.append(shared)
        statements.append(body_call(table, shared))
        if table.cases.len() != 0:
            lowered.append(explicit_test(table, shared))
    else:
        for statement in body:
            statements.append(statement)
    if table.rows is Node or table.cases.len() != 0:
        lowered.append(discovery(table))
    lowered.append(test_like(table, '', supplied(table, true), statements, true))
    return Ok(None)

fn uses_helpers(nodes: list[Node]) -> bool:
    for node in nodes:
        if node.kind == 'TestDeclaration' and node.value.ends_with(DISCOVERY):
            return true
        if node.kind == 'Decorator' and uses_helpers([node.children.get(1)]):
            return true
    return false

export fn lower_tables(nodes: list[Node]) -> Result[list[Node], ParseIssue]:
    let lowered: list[Node] = []
    for node in nodes:
        let declaration = test_of(node)
        if declaration is not Node:
            lowered.append(node)
            continue
        let wrapper: Option[Node] = None
        if node.kind == 'Decorator':
            wrapper := node
        let routine = declaration.children.get(0)
        try rewrite(Table(declaration, wrapper, routine, routine.children.get(0).children), lowered)
    if not uses_helpers(lowered):
        return Ok(lowered)
    let at = lowered.get(0).token
    let names: list[Node] = []
    for name in HELPERS:
        names.append(Node('ImportedName', name, at, []))
    let start: int64 = lowered.get(0).kind == 'ModuleDeclaration' ? 1 : 0
    lowered.insert(start, Node('ImportStatement', TABLES, at, names))
    return Ok(lowered)
