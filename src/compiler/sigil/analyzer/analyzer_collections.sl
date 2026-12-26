from parser_ast import Node
from lexer_core import Token
from analyzer_symbols import GenericParameters, Signature

export fn mutates_collection(method: string) -> bool:
    return method in ['append', 'insert', 'set', 'pop', 'pop_first', 'add', 'remove', 'reverse', 'clear', 'sort']

export fn collection_method(family: string, name: string, element: string, value: string, supplied: int64, token: Token) -> Option[Signature]:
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
            types := supplied == 2 ? ['int64', element] : ['int64']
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
            types := supplied == 2 ? ['int64', element] : ['int64']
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
    # This path uses the call checker to check positional inputs.
    let parameters: list[Node] = []
    for kind in types:
        let annotation = Node('TypeAnnotation', kind, token, [])
        parameters.append(Node('Parameter', '', token, [annotation]))
    return Signature(`{owner}.{name}`, token, parameters, types, returns, [], GenericParameters())
