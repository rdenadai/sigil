from analyzer_symbols import GenericParameters, Signature
from lexer_core import Token
from parser_ast import Node

export fn text_scalar(kind: string) -> bool:
    return kind in ['string', 'char', 'bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64', 'complex']

export fn text_method(kind: string, name: string, supplied: int64, token: Token) -> Option[Signature]:
    let owner = kind
    let formal: list[string] = []
    let types: list[string] = []
    let result = ''
    if kind == 'char':
        if name in ['is_letter', 'is_digit', 'is_space']:
            result := 'bool'
        else if name in ['lower', 'upper']:
            result := 'string'
    else if kind in ['float32', 'float64'] and name == 'to_string' and supplied > 0:
        owner := 'float'
        formal := ['decimals']
        types := ['int64']
        result := 'string'
    else if kind == 'string':
        if name in ['contains', 'starts_with', 'ends_with', 'find', 'find_last']:
            formal := ['text']
            types := ['string']
            result := name in ['find', 'find_last'] ? 'option:index' : 'bool'
        else if name in ['split', 'split_once']:
            formal := ['separator']
            types := ['string']
            result := name == 'split' ? 'list:text' : 'option:pair'
        else if name == 'replace':
            formal := ['old', 'new']
            types := ['string', 'string']
            result := 'string'
        else if name in ['trim', 'trim_start', 'trim_end', 'lower', 'upper']:
            result := 'string'
        else if name == 'slice':
            formal := supplied == 1 ? ['start'] : ['start', 'end']
            types := supplied == 1 ? ['int64'] : ['int64', 'int64']
            result := 'string'
        else if name in ['pad_start', 'pad_end']:
            formal := supplied == 1 ? ['width'] : ['width', 'fill']
            types := supplied == 1 ? ['int64'] : ['int64', 'char']
            result := 'string'
        else if name == 'repeat':
            formal := ['count']
            types := ['int64']
            result := 'string'
        else if name == 'lines':
            result := 'list:text'
        else if name == 'join':
            formal := ['parts']
            types := ['list[string]']
            result := 'string'
        else if name == 'len':
            result := 'int64'
    if result == '':
        return None
    let parameters: list[Node] = []
    for index in 0..types.len():
        let annotation = Node('TypeAnnotation', types.get(index), token, [])
        parameters.append(Node('Parameter', formal.get(index), token, [annotation]))
    return Signature(`{owner}.{name}`, token, parameters, types, result, [], GenericParameters())
