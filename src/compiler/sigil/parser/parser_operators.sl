export fn ordered_comparison(kind: string) -> bool:
    return kind == '<' or kind == '<=' or kind == '>' or kind == '>='

export fn comparison(kind: string) -> bool:
    return kind == '==' or kind == '!=' or kind == '<' or kind == '<=' or kind == '>' or kind == '>=' or kind == 'IN'

export fn collection_type(kind: string) -> bool:
    return kind == 'LIST' or kind == 'MAP' or kind == 'SET' or kind == 'TUPLE' or kind == 'ARRAY'

export fn type_annotation(kind: string) -> bool:
    return kind == 'INT8' or kind == 'INT32' or kind == 'INT64' or kind == 'FLOAT32' or kind == 'FLOAT64' or kind == 'BOOL' or kind == 'STRING' or kind == 'NONE' or kind == 'CHAR' or kind == 'BYTE' or kind == 'COMPLEX' or kind == 'CALLABLE' or kind == 'OBJECT' or kind == 'SELF_TYPE' or kind == 'ELLIPSIS'

export fn binding_power(kind: string) -> int64:
    return match kind:
        '..' => 2
        '..=' => 2
        'OR' => 3
        'AND' => 4
        '??' => 5
        '==' => 6
        '!=' => 6
        '<' => 6
        '<=' => 6
        '>' => 6
        '>=' => 6
        'IN' => 6
        '|' => 7
        '^' => 8
        '&' => 9
        '<<' => 10
        '>>' => 10
        '+' => 11
        '-' => 11
        '*' => 12
        '/' => 12
        '//' => 12
        '%' => 12
        '**' => 14
        _ => 0

export fn compound_assignment(kind: string) -> bool:
    return kind == '+=' or kind == '-=' or kind == '*=' or kind == '/=' or kind == '//=' or kind == '%=' or kind == '**=' or kind == '&=' or kind == '|=' or kind == '^=' or kind == '<<=' or kind == '>>='

export fn expression_start(kind: string) -> bool:
    return kind == '$' or kind == '_' or kind == 'MATCH' or kind == 'ANY' or kind == 'ALL' or kind == 'IDENTIFIER' or kind == 'SELF' or kind == 'SUPER' or kind == '!' or kind == 'COMPTIME' or kind == 'CUSTOM_NUMERIC' or kind == 'COMPLEX' or kind == 'INTEGER' or kind == 'FLOAT' or kind == 'BOOLEAN' or kind == 'STRING' or kind == 'NONE' or kind == 'CHAR' or kind == 'BYTE' or kind == 'COMPLEX' or kind == 'CALLABLE' or kind == 'OBJECT' or kind == 'SELF_TYPE' or kind == 'ELLIPSIS' or kind == '(' or kind == '[' or kind == '{' or kind == '-' or kind == '~' or kind == 'NOT' or kind == 'LAMBDA' or kind == 'λ' or kind == 'AWAIT' or kind == 'TRY' or kind == 'PERFORM' or kind == 'HANDLE' or kind == 'RESUME' or kind == 'ABORT' or kind == '`' or type_annotation(kind)
