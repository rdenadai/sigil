from analyzer_ffi import is_c_pointer
from codegen_records import LoweredRecord, record_type

export fn integer_width(kind: string) -> int64:
    return match kind:
        'bool' => 1
        'byte' => 8
        'int8' => 8
        'int32' => 32
        'char' => 32
        'int64' => 64
        _ => 0

export fn floating(kind: string) -> bool:
    return kind in ['float32', 'float64']

export fn scalar(kind: string) -> bool:
    return integer_width(kind) > 0 or floating(kind) or kind == 'string'

export fn width(kind: string) -> int64:
    return match kind:
        'float32' => 32
        'float64' => 64
        'string' => 64
        _ => integer_width(kind)

export fn list_element(kind: string) -> string:
    return kind.starts_with('list[') and kind.ends_with(']') ? kind.slice(5, kind.len() - 1) : ''

export fn element_storage_type(kind: string) -> string:
    return kind == 'bool' ? 'i8' : llvm_type(kind)

export fn sum_parts(kind: string) -> list[string]:
    if kind.starts_with('Option[') and kind.ends_with(']'):
        return [kind.slice(7, kind.len() - 1)]
    if not kind.starts_with('Result[') or not kind.ends_with(']'):
        return []
    let depth = 0
    let index: int64 = 7
    loop index < kind.len() - 1:
        let part = kind.slice(index, index + 1)
        if part == '[':
            depth += 1
        else if part == ']':
            depth -= 1
        else if depth == 0 and part == ',':
            return [kind.slice(7, index).trim(), kind.slice(index + 1, kind.len() - 1).trim()]
        index += 1
    return []

export fn available(kind: string, layouts: map[string, LoweredRecord]) -> bool:
    if scalar(kind) or is_c_pointer(kind) or layouts.get(kind) is LoweredRecord:
        return true
    let element = list_element(kind)
    if element != '':
        return available(element, layouts)
    let parts = sum_parts(kind)
    if parts.len() == 0:
        return false
    for part in parts:
        if part != 'none' and not available(part, layouts):
            return false
    return true

export fn payload_type(kind: string) -> string:
    return kind == 'none' ? 'i8' : llvm_type(kind)

export fn llvm_type(kind: string) -> string:
    if is_c_pointer(kind) or list_element(kind) != '':
        return 'ptr'
    let parts = sum_parts(kind)
    if parts.len() == 1:
        return `\{ i1, {payload_type(parts.get(0))} \}`
    if parts.len() == 2:
        return `\{ i8, {payload_type(parts.get(0))}, {payload_type(parts.get(1))} \}`
    return match kind:
        'none' => 'void'
        'float32' => 'float'
        'float64' => 'double'
        'string' => 'ptr'
        _ => width(kind) == 0 ? record_type(kind) : `i{width(kind)}`

fn c_extension(kind: string) -> string:
    return match kind:
        'bool' or 'byte' => 'zeroext'
        'int8' => 'signext'
        _ => ''

export fn c_parameter_type(kind: string) -> string:
    let extension = c_extension(kind)
    let ty = llvm_type(kind)
    return extension == '' ? ty : `{ty} {extension}`

export fn c_variadic_type(parameters: list[string]) -> string:
    let fixed: list[string] = []
    for kind in parameters:
        fixed.append(kind == 'string' ? 'ptr' : llvm_type(kind))
    fixed.append('...')
    return `({', '.join(fixed)})`

export fn c_return_type(kind: string) -> string:
    let extension = c_extension(kind)
    let ty = llvm_type(kind)
    return extension == '' ? ty : `{extension} {ty}`
