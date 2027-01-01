from parser_ast import Node
from lexer_core import Token
from analyzer_symbols import AnalysisIssue, GenericParameters, Signature

export fn mutates_collection(method: string) -> bool:
    return method in ['append', 'insert', 'set', 'pop', 'pop_first', 'add', 'remove', 'reverse', 'clear', 'sort']

export fn collection_only_key(call: Node) -> bool:
    if call.children.len() != 1:
        return false
    let argument = call.children.get(0)
    return argument.kind not in ['SpreadExpression', 'TypeArguments'] and (argument.kind != 'NamedArgument' or argument.value == 'key')

export fn collection_get_fallback(call: Node) -> Node:
    let arguments: list[Node] = []
    for argument in call.children:
        arguments.append(argument)
    if arguments.len() == 1:
        let absent = Node('NoneLiteral', '', call.token, [])
        arguments.append(arguments.get(0).kind == 'NamedArgument' ? Node('NamedArgument', 'fallback', call.token, [absent]) : absent)
    return Node(call.kind, 'get_or', call.token, arguments)

# An apparent type argument on a junction field denotes a name or a
# projection. Rebuild the same expression for analysis and evaluation.
export fn junction_field_index(index: Node) -> Node:
    let parts = index.value.split('.')
    if parts.len() == 1:
        return Node('Identifier', index.value, index.token, [])
    let children: list[Node] = []
    let position = parts.len()
    let stop = index.token.column + index.value.len()
    loop position > 0:
        position -= 1
        let name = parts.get(position)
        let token = Token { ...index.token, value: name, column: stop - name.len(), end_column: stop }
        children := [Node('ClassMemberAccess', name, token, children)]
        stop -= name.len() + 1
    return children.get(0)

# PriorityQueue chooses a concrete Ranked class from the caller's key type.
# Both analyzer and codegen use the same synthetic call for argument placement.
export fn priority_queue_ranked(call: Node) -> Node:
    let args: list[Node] = []
    let has_key = false
    for index in 0..call.children.len():
        let arg = call.children.get(index)
        if arg.kind == 'TypeArguments' or (call.kind == 'IndexedCall' and index == call.children.len() - 1):
            continue
        if arg.kind == 'NamedArgument' and arg.value == 'by' or arg.kind != 'NamedArgument' and args.len() == 1:
            has_key := true
        args.append(arg)
    if not has_key:
        let token = call.token
        let param = Node('Parameter', '$priority-item', token, [Node('Unannotated', '', token, [])])
        let value = Node('Identifier', param.value, token, [])
        let key_function = Node('LambdaExpression', '<lambda>', token, [
            Node('Parameters', '', token, [param]), Node('ReturnType', '', token, []), Node('Block', '', token, [value]),
            Node('TypeParameters', '', token, []), Node('EffectList', '', token, [])
        ])
        args.append(Node('NamedArgument', 'by', token, [key_function]))
    return Node('CallExpression', 'ranked', call.token, args)

export class SortArguments:
    pub callback: Option[Node]
    pub descending: Option[Node]

    fn new(callback: Option[Node], descending: Option[Node]):
        self.callback = callback
        self.descending = descending

export fn sort_arguments(member: Node) -> Result[SortArguments, AnalysisIssue]:
    let callback: Option[Node] = None
    let descending: Option[Node] = None
    let named = false
    for node in member.children:
        let parameter = node.value
        if node.kind == 'NamedArgument':
            named := true
            if parameter not in ['by', 'descending']:
                return Err(AnalysisIssue { token: node.token, code: 'E0363', message: `Unknown argument '{parameter}'` })
        else if node.kind in ['SpreadExpression', 'TypeArguments']:
            return Err(AnalysisIssue { token: node.token, code: '', message: '' })
        else if named:
            return Err(AnalysisIssue { token: node.token, code: 'E0363', message: 'Positional argument cannot follow named argument' })
        else if callback is None:
            parameter := 'by'
        else if descending is None:
            parameter := 'descending'
        else:
            return Err(AnalysisIssue { token: member.token, code: 'E0306', message: 'Function expects at most 2 arguments' })
        if parameter == 'by':
            if callback is not None:
                return Err(AnalysisIssue { token: node.token, code: 'E0363', message: `Argument '{parameter}' was provided more than once` })
            callback := node
        else:
            if descending is not None:
                return Err(AnalysisIssue { token: node.token, code: 'E0363', message: `Argument '{parameter}' was provided more than once` })
            descending := node
    return Ok(SortArguments(callback, descending))

# The MapPart selector is compile-time metadata, so only the needle is
# evaluated. Both arguments may be named and appear in either order.
export fn map_needle_index(arguments: list[Node]) -> int64:
    if arguments.len() == 2 and arguments.get(0).kind == 'NamedArgument' and arguments.get(0).value == 'by':
        return 1
    return 0

export fn collection_argument(node: Node) -> Node:
    return node.kind == 'NamedArgument' ? node.children.get(0) : node

export fn collection_method(family: string, name: string, element: string, value: string, supplied: int64, token: Token, by_value: bool = false) -> Option[Signature]:
    let types: list[string] = []
    let returns = ''
    let owner = family
    if name == 'len':
        returns := 'int64'
        owner := family in ['map', 'array'] ? family : 'collection'
    else if name == 'clear' and family != 'array':
        returns := 'none'
    else if family == 'map':
        if name == 'get':
            types := supplied == 1 ? [element] : [element, value]
            returns := supplied == 1 ? 'option:element' : value
        else if name == 'set':
            types := [element, value]
            returns := 'none'
        else if name == 'contains':
            types := [element]
            returns := 'bool'
        else if name == 'remove':
            types := [element]
            returns := 'option:element'
        else if name == 'keys' or name == 'values':
            returns := name == 'keys' ? 'list:key' : 'list:value'
    else if name == 'contains':
        types := [element]
        returns := 'bool'
    else if family == 'array':
        if name == 'get':
            types := supplied >= 2 ? ['int64', element] : ['int64']
            returns := element
        else if name == 'set':
            types := ['int64', element]
            returns := 'none'
    else if family == 'set':
        if name in ['add', 'remove']:
            types := [element]
            returns := 'bool'
    else:
        if name == 'get':
            types := supplied >= 2 ? ['int64', element] : ['int64']
            returns := element
        else if name == 'append':
            types := [element]
            returns := 'none'
        else if name in ['set', 'insert']:
            types := ['int64', element]
            returns := 'none'
        else if name == 'remove':
            types := ['int64']
            returns := element
        else if name in ['pop', 'pop_first']:
            returns := 'option:element'
        else if name == 'reverse':
            returns := 'none'
    if returns == '':
        return None
    # Preserve public argument names for the shared call diagnostics.
    let parameters: list[Node] = []
    for kind in types:
        let annotation = Node('TypeAnnotation', kind, token, [])
        let parameter = 'value'
        if parameters.len() == 0:
            if family == 'map' and not by_value:
                parameter := 'key'
            else if family != 'set' and name in ['get', 'set', 'insert', 'remove']:
                parameter := 'index'
        else if name == 'get':
            parameter := 'fallback'
        parameters.append(Node('Parameter', parameter, token, [annotation]))
    return Signature(`{owner}.{name}`, token, parameters, types, returns, [], GenericParameters())
