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

export fn c_llvm_type(kind: string) -> string:
    if is_c_pointer(kind):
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
