from analyzer_c_names import c_header_names, c_runtime_names

export fn runtime_c_name(name: string) -> bool:
    let names = c_runtime_names()
    return names.contains(` {name} `)

export fn reserved_c_name(name: string) -> bool:
    let names = c_header_names()
    if names.contains(` {name} `) or name.contains('__') or (name.len() >= 2 and
        name.starts_with('_') and 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.contains(name.slice(1, 2))):
        return true
    let end = name.find_last('_')
    if end is int64:
        let prefix = name.slice(0, end)
        let suffix = name.slice(end + 1, name.len())
        return suffix in ['MIN', 'MAX', 'C'] and (prefix.starts_with('INT') or prefix.starts_with('UINT') or
            prefix in ['SIZE', 'PTRDIFF', 'WCHAR', 'WINT', 'SIG_ATOMIC'])
    return false

export fn is_c_identifier(name: string) -> bool:
    let first = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_'
    let remaining = ''.join([first, '0123456789'])
    let index = 0
    for character in name:
        let alphabet = index == 0 ? first : remaining
        if not alphabet.contains(string(character)):
            return false
        index += 1
    return index > 0

export fn is_c_scalar(kind: string) -> bool:
    return kind in ['bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64']

export fn is_c_pointer(kind: string) -> bool:
    return kind.starts_with('ptr[') or kind == 'cstring'

export fn is_c_callback(kind: string) -> bool:
    return kind.starts_with('cfn[')

export fn c_llvm_type(kind: string) -> string:
    if is_c_pointer(kind) or is_c_callback(kind):
        return 'pointer'
    return match kind:
        'bool' => 'i1'
        'int8' or 'byte' => 'i8'
        'int32' => 'i32'
        'int64' => 'i64'
        'float32' => 'f32'
        'float64' => 'f64'
        'string' or 'cstring' => 'pointer'
        'none' => 'void'
        _ => kind

export fn compiler_c_signature(name: string) -> string:
    return match name:
        'abort' => '->void'
        'atoi' => 'pointer->i32'
        'free' => 'pointer->void'
        'malloc' => 'i64->pointer'
        'putchar' => 'i32->i32'
        'strcmp' => 'pointer,pointer->i32'
        _ => ''
