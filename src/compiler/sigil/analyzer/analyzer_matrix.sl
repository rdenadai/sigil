from lexer_core import Token
from parser_ast import Node
from analyzer_scalars import compatible
from analyzer_records import RecordLayouts

export const MATRIX_ERROR_KIND = 'sigil_module_3_std_7_numbers_6_matrix___MatrixError'
export fn matrix_element(kind: string) -> bool:
    return kind in ['bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64']

export fn matrix_is_reduction(name: string) -> bool:
    return name in ['sum', 'prod', 'min', 'max', 'mean', 'argmin', 'argmax', 'all', 'any']

export fn matrix_is_elementwise(name: string) -> bool:
    return name in ['sqrt', 'exp', 'expm1', 'log', 'log1p', 'log2', 'log10', 'sin', 'cos', 'tan',
                    'asin', 'acos', 'atan', 'floor', 'ceil', 'trunc', 'round']

export fn matrix_method_requirement(name: string) -> string:
    if name == 'pow' or matrix_is_elementwise(name):
        return 'floats'
    if name in ['all', 'any', 'both', 'either', 'negated']:
        return 'a mask'
    if (matrix_is_reduction(name) or name in ['abs', 'negate', 'matmul', 'clip', 'argsort', 'unique', 'searchsorted',
                                            'cumsum', 'cumprod', 'sort', 'std', 'var', 'median', 'quantile']):
        return 'numbers'
    return ''

export fn matrix_reduction_element(name: string, element: string) -> string:
    if name in ['argmin', 'argmax']:
        return 'int64'
    if name in ['mean', 'std', 'var', 'median', 'quantile'] and element in ['byte', 'int8', 'int32', 'int64']:
        return 'float64'
    # A total of bytes would overflow almost at once.
    if name in ['sum', 'prod', 'cumsum', 'cumprod'] and element == 'byte':
        return 'int64'
    return element

export fn matrix_product_element(element: string) -> string:
    return element == 'byte' ? 'int32' : element

export fn matrix_integer_exact(value: int64, kind: string) -> bool:
    if value == 0:
        return true
    let remaining: int64 = value > 0 ? -value : value
    loop remaining % 2 == 0:
        remaining //= 2
    let limit: int64 = kind == 'float32' ? -16777216 : -9007199254740992
    return remaining > limit

export fn matrix_conversion(source: string, destination: string) -> string:
    if source == destination:
        return ''
    let rounds = destination == 'float32' and source in ['int32', 'int64'] or destination == 'float64' and source == 'int64'
    if compatible(destination, source) and not rounds:
        return ''
    if matrix_element(source) and matrix_element(destination):
        return ''.join(['Convert it explicitly, as in `', destination, '(value)`, or choose another element type'])
    return `Give a value of type {destination}`

export fn matrix_context(expected: string, records: RecordLayouts) -> string:
    let kind = expected
    loop records.base(kind) == 'Option':
        kind := records.arguments(kind).get(0)
    if records.base(kind) == 'Union':
        let matrix = ''
        for part in records.arguments(kind):
            if records.base(part) == 'Matrix':
                if matrix != '':
                    return ''
                matrix := part
        kind := matrix
    return records.base(kind) == 'Matrix' ? records.arguments(kind).get(0) : ''

export fn literal_matrix_shape(node: Node) -> Option[list[int64]]:
    if node.kind != 'MatrixLiteral':
        return None
    let shape: list[int64] = []
    let annotation = node.children.get(node.children.len() - 1)
    for axis in annotation.value.split(','):
        shape.append(int64(axis))
    return shape

export fn broadcast_shapes(left: list[int64], right: list[int64]) -> bool:
    for index in 0..min(left.len(), right.len()):
        let a = left.get(left.len() - index - 1)
        let b = right.get(right.len() - index - 1)
        if a != b and a != 1 and b != 1:
            return false
    return true
