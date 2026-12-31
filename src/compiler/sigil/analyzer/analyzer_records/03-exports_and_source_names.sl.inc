export fn type_source(node: Node) -> string:
    if node.kind == 'TypeNamedArgument':
        return `{node.value}={type_source(node.children.get(0))}`
    if node.token.kind == '{':
        let fields: list[string] = []
        for field in node.children:
            if field.kind == 'RowTail':
                fields.append(field.value == '' ? '...' : `...{field.value}`)
            else:
                fields.append(`{field.value}: {type_source(field.children.get(0))}`)
        return ''.join(['{', ', '.join(fields), '}'])
    let name = node.token.kind == 'IDENTIFIER' ? node.value : node.token.value
    if node.children.len() == 0:
        return name
    let arguments: list[string] = []
    for argument in node.children:
        if argument.kind != 'EffectList':
            arguments.append(type_source(argument))
    return `{name}[{', '.join(arguments)}]`

fn builtin_protocol(name: string) -> bool:
    return match name:
        'Stringable' => true
        'Equatable' => true
        'Hashable' => true
        'Comparable' => true
        'Cloneable' => true
        'Sized' => true
        'Addable' => true
        'Subtractable' => true
        'Multipliable' => true
        'Divisible' => true
        'Negatable' => true
        'Error' => true
        _ => false

fn bound_failure(kind: string, protocol_name: string) -> string:
    return `Type '{kind}' does not conform to protocol '{protocol_name}'`

export fn describe_record_type(kind: string) -> string:
    return kind.replace('$', '')

export class ModuleExports:
    pub identity_templates: map[string, Node] = {}
    pub namespaces: map[string, string] = {}
    pub c_imports: map[string, Signature] = {}
    pub c_exports: map[string, Signature] = {}
    pub values: map[string, Binding] = {}
    pub written_values: set[string] = {}
    pub initial_numbers: map[string, int64] = {}
    pub functions: map[string, Signature] = {}
    pub effects: map[string, EffectOperations] = {}
    pub effect_catalog: map[string, EffectOperations] = {}
    pub record_types: map[string, string] = {}
    pub named_types: map[string, string] = {}
    pub class_names: map[string, string] = {}
    pub class_catalog: map[string, ClassLayout] = {}
    pub other_names: set[string] = {}
    pub incomplete: bool = false
    pub source_filename: string = ''
    pub contract_lines: list[string] = []
    pub pending_purity: bool = false
    pub constant_aggregates: map[string, ConstantValue] = {}
    pub proof_collections: map[string, Node] = {}
    pub proof_initializers: list[Node] = []
    pub proof_functions: map[string, Signature] = {}
    pub comptime_imports: map[string, Signature] = {}
    pub comptime_values: map[string, Binding] = {}
    pub comptime_paths: map[string, string] = {}
    pub proof_bindings: list[Binding] = []
    pub stable_list_lengths: set[string] = {}
    pub private_readonly_lists: set[string] = {}
    pub proof_annotations: list[Annotation] = []
    pub proof_specializations: list[SpecializedCall] = []
    pub numeric_templates: map[string, Node] = {}
    pub numeric_helpers: map[string, Signature] = {}
    pub numeric_globals: map[string, Binding] = {}
    pub numeric_expansions: map[string, Node] = {}
    pub safe_member_types: map[string, string] = {}
    pub layouts: RecordLayouts = RecordLayouts()

export fn signed_integer_literal(node: Node) -> Option[int64]:
    if node.kind == 'IntegerLiteral':
        return integer_literal(node.value)
    if node.kind == 'UnaryExpression' and (node.token.kind == '-' or node.token.kind == '+'):
        let child = node.children.get(0)
        if node.token.kind == '-' and child.kind == 'IntegerLiteral' and minimum_integer_magnitude(child.value):
            return int64.lowest()
        let operand = signed_integer_literal(child)
        if node.token.kind == '-' and operand is int64 and operand == int64.lowest():
            return None
        if operand is not None:
            return node.token.kind == '-' ? -(operand ?? 0) : operand
    if node.kind == 'UnaryExpression' and node.token.kind == '~':
        let operand = signed_integer_literal(node.children.get(0))
        if operand is not None:
            return ~(operand ?? 0)
    return None

fn numeric_literal_kind(node: Node) -> int32:
    if node.kind == 'IntegerLiteral':
        return 3
    if node.kind == 'FloatLiteral':
        return 1
    if node.kind == 'UnaryExpression' or node.kind == 'Parenthesized':
        return numeric_literal_kind(node.children.get(0))
    if node.kind == 'MatchExpression' and node.children.len() > 1:
        let kind: int32 = 3
        for index in 1..node.children.len():
            let arm = node.children.get(index)
            let value = arm.children.get(arm.children.len() - 1)
            let arm_kind = numeric_literal_kind(value)
            if arm_kind == 0:
                return 0
            kind := min(kind, arm_kind)
        return kind
    if node.kind == 'TernaryExpression' or node.kind == 'BinaryExpression':
        let ternary = node.kind == 'TernaryExpression'
        let operator = node.token.kind
        if not ternary and operator != '+' and operator != '-' and operator != '*' and operator != '/' and operator != '//' and operator != '%' and operator != '**':
            return 0
        let left = numeric_literal_kind(node.children.get(ternary ? 1 : 0))
        let right = numeric_literal_kind(node.children.get(ternary ? 2 : 1))
        if left == 0 or right == 0:
            return 0
        return operator == '/' or left == 1 or right == 1 ? 1 : 3
    return 0

export fn argument_rank(value: Node) -> int32:
    if value.kind in ['ListLiteral', 'SetLiteral', 'ArrayLiteral', 'TupleLiteral', 'MapLiteral', 'MapEntry']:
        let rank: int32 = 4
        for child in value.children:
            if child.kind not in ['StringLiteral', 'BooleanLiteral', 'CharLiteral', 'NoneLiteral', 'ByteLiteral']:
                rank := min(rank, argument_rank(child))
        return rank == 4 ? 0 : rank
    let kind = numeric_literal_kind(value)
    if kind == 3:
        let number = signed_integer_literal(value)
        if number is not None and not fits_int32(number ?? 0):
            return 2
    return kind

fn contains_empty_literal(node: Node) -> bool:
    if node.kind not in ['ListLiteral', 'SetLiteral', 'MapLiteral', 'ArrayLiteral', 'TupleLiteral', 'MapEntry']:
        return false
    if node.children.len() == 0:
        return node.kind != 'TupleLiteral'
    for child in node.children:
        if contains_empty_literal(child):
            return true
    return false

export fn record_argument_order(arguments: list[Node], count: int64) -> list[int64]:
    if count <= 1:
        return count == 0 ? [] : [0]
    # Stable ordering matches the reference analyzer: nonnumeric values decide
    # types before floating, wide integer and ordinary integer literals.
    let ranks: list[int32] = []
    for index in 0..count:
        let value = arguments.get(index).children.get(0)
        ranks.append(contains_empty_literal(value) ? 4 : argument_rank(value))
    let order: list[int64] = []
    for rank in 0..5:
        for index in 0..ranks.len():
            if ranks.get(index) == rank:
                order.append(index)
    return order

fn ordered(operator: string, order: int64) -> Option[bool]:
    return match operator:
        '==' => order == 0
        '!=' => order != 0
        '<' => order < 0
        '<=' => order <= 0
        '>' => order > 0
        '>=' => order >= 0
        _ => None

# The value of a contract condition that reads only literals and these names, as far as the reference folds it.
export fn contract_integer(node: Node, known: map[string, int64]) -> Option[int64]:
    if node.kind == 'Identifier':
        return known.get(node.value)
    if node.kind == 'Parenthesized':
        return contract_integer(node.children.get(0), known)
    if node.kind == 'BinaryExpression' and node.token.kind in ['%', '//']:
        let lhs = contract_integer(node.children.get(0), known)
        let rhs = contract_integer(node.children.get(1), known)
        if lhs is int64 and rhs is int64 and lhs >= 0 and rhs > 0:
            return node.token.kind == '%' ? lhs % rhs : lhs // rhs
        return None
    return signed_integer_literal(node)

fn contract_comparison(operator: string, left: Node, right: Node, integers: map[string, int64],
                       booleans: map[string, bool]) -> Option[bool]:
    if left.kind == 'StringLiteral' and right.kind == 'StringLiteral':
        return ordered(operator, left.value == right.value ? 0 : left.value < right.value ? -1 : 1)
    if left.kind == 'FloatLiteral' and right.kind == 'FloatLiteral':
        let first = float64.parse(left.value.replace('_', ''))
        let second = float64.parse(right.value.replace('_', ''))
        return match (first, second):
            (Ok(x), Ok(y)) => ordered(operator, x < y ? -1 : x > y ? 1 : 0)
            _ => None
    let a = contract_integer(left, integers)
    let b = contract_integer(right, integers)
    if a is int64 and b is int64:
        return match operator:
            '==' => a == b
            '!=' => a != b
            '<' => a < b
            '<=' => a <= b
            '>' => a > b
            '>=' => a >= b
            _ => None
    if operator in ['==', '!=']:
        let first = contract_truth(left, integers, booleans)
        let second = contract_truth(right, integers, booleans)
        if first is bool and second is bool:
            return (first == second) == (operator == '==')
    return None

export fn contract_truth(node: Node, integers: map[string, int64], booleans: map[string, bool]) -> Option[bool]:
    if node.kind == 'Identifier':
        return booleans.get(node.value)
    if node.kind == 'BooleanLiteral':
        return node.value == 'true'
    if node.kind == 'Parenthesized':
        return contract_truth(node.children.get(0), integers, booleans)
    if node.kind == 'UnaryExpression' and node.token.kind == 'NOT':
        let operand = contract_truth(node.children.get(0), integers, booleans)
        return operand is bool ? not operand : None
    if node.kind == 'ChainedComparisonExpression':
        let operators = node.children.get(0).children
        let operands = node.children.get(1).children
        for index in 0..operators.len():
            let result = contract_comparison(operators.get(index).token.kind, operands.get(index),
                                                  operands.get(index + 1), integers, booleans)
            if result is None or not (result ?? false):
                return result
        return true
    if node.kind not in ['BinaryExpression', 'LogicalExpression']:
        return None
    let operator = node.token.kind
    if operator in ['AND', 'OR']:
        let lhs = contract_truth(node.children.get(0), integers, booleans)
        if lhs is not bool:
            return None
        if lhs == (operator == 'OR'):
            return lhs
        return contract_truth(node.children.get(1), integers, booleans)
    return contract_comparison(operator, node.children.get(0), node.children.get(1), integers, booleans)

# A value of type None is a variable, a field or `None` itself, or else what a call gives.
export fn gives_no_value(node: Node) -> bool:
    let value = node
    loop value.kind in ['ClassMemberAccess', 'Parenthesized'] and value.children.len() != 0:
        value := value.children.get(0)
    # A part of a spread tuple names a place, too.
    return value.kind not in ['Identifier', 'ClassMemberAccess', 'NoneLiteral', 'TupleCallPart']
