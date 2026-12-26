fn global_text(name: string, value: string) -> string:
    let hex = encoding.hex(encoding.utf8(value))
    let bytes: list[string] = []
    let index: int64 = 0
    loop index < hex.len():
        bytes.append(''.join(['\\', hex.slice(index, index + 2)]))
        index += 2
    let length = hex.len() // 2 + 1
    bytes.append('\\00')
    let spelling = ''.join(bytes)
    return `@{name} = private unnamed_addr constant [{length} x i8] c"{spelling}"`

fn register_unit(unit: CompileUnit, functions: map[string, Signature], layouts: map[string, LoweredRecord], is_entry: bool) -> Result[None, CodegenError]:
    for signature in unit.analysis.signatures:
        if (signature.effects.len() != 0 or signature.blocking or signature.asynchronous or
            signature.generics.names.len() != 0 or
            (signature.return_type != 'none' and not available(signature.return_type, layouts))):
            return Err(CodegenError { message: `Native codegen has no lowering for signature of {signature.name}` })
        if signature.name == 'main' and signature.return_type not in ['none', 'int32']:
            return Err(CodegenError { message: 'Native codegen cannot lower this main result' })
        if signature.name == 'main' and not is_entry:
            return Err(CodegenError { message: `Only the entry module can declare main: '{unit.filename}'` })
        for parameter in signature.parameter_types:
            if not available(parameter, layouts):
                return Err(CodegenError { message: `Native codegen cannot lower parameter type {parameter}` })
        functions.set(qualified(unit.analysis.module_name, signature.name), signature)
    return Ok(None)

fn emit_unit(unit: CompileUnit, functions: map[string, Signature], constants: map[string, string],
             layouts: map[string, LoweredRecord], sections: list[string]) -> Result[None, CodegenError]:
    for parsed in unit.nodes:
        if parsed.kind in ['ImportStatement', 'ModuleDeclaration', 'RecordDeclaration'] or parsed.kind == 'ExportDeclaration' and parsed.value == 'names':
            continue
        let node = parsed.kind == 'ExportDeclaration' ? parsed.children.get(0) : parsed
        if node.kind in ['RecordDeclaration', 'ExternWrapper']:
            continue
        if node.kind not in ['FunctionDeclaration', 'MainDeclaration']:
            return Err(unsupported(node))
        let signature = functions.get(qualified(unit.analysis.module_name, node.value))
        if signature is not Signature:
            return Err(unsupported(node))
        let lowered = try ScalarFunction(unit, functions, constants, layouts).lower(signature)
        for line in lowered:
            sections.append(line)
    return Ok(None)

export fn emit_scalar_ir(units: list[CompileUnit]) -> Result[string, CodegenError]:
    let functions: map[string, Signature] = {}
    let layouts = record_layouts(units)
    let last = units.len() - 1
    for index in 0..units.len():
        try register_unit(units.get(index), functions, layouts, index == last)
    if last < 0 or functions.get(qualified(units.get(last).analysis.module_name, 'main')) is None:
        return Err(CodegenError { message: 'Native codegen requires a main function' })
    let sections = [global_text('.integer_overflow', 'integer overflow'),
                    global_text('.zero_divisor', 'division by zero'),
                    global_text('.invalid_shift', 'the shift count is negative, or not less than the number of bits'),
                    global_text('.invalid_byte_cast', 'the value does not fit byte'),
                    global_text('.invalid_float_cast', 'the float value does not fit the integer type'),
                    'declare void @sigil_trap_report(ptr, ptr, i64)', 'declare void @sigil_stop(i32)',
                    'declare void @sigil_print_i32(i32)', 'declare void @sigil_print_i64(i64)',
                    'declare void @sigil_print_bool(i32)', 'declare void @sigil_print_char(i32)',
                    'declare void @sigil_print_f32(float)', 'declare void @sigil_print_f64(double)',
                    'declare ptr @sigil_string_new_static(ptr, i64, i64)',
                    'declare void @sigil_print_string(ptr)', 'declare void @sigil_string_release(ptr)',
                    'declare void @sigil_string_retain(ptr)', 'declare ptr @sigil_string_concat(ptr, i64)',
                    'declare ptr @sigil_ffi_cstring(ptr)', 'declare ptr @sigil_ffi_string(ptr)',
                    'declare i32 @sigil_string_compare(ptr, ptr)', 'declare ptr @sigil_string_from_scalar(i32)',
                    'declare ptr @sigil_format_bool(i32)', 'declare ptr @sigil_format_i32(i32)',
                    'declare ptr @sigil_format_i64(i64)', 'declare ptr @sigil_format_f32(float)',
                    'declare ptr @sigil_format_f64(double)']
    let external: map[string, string] = { 'free': 'declare void @free(ptr)' }
    for signature in functions.values():
        let name = signature.c_import_name
        if name != '':
            let params: list[string] = []
            for kind in signature.parameter_types:
                params.append(c_parameter_type(kind))
            let declaration = `declare {c_return_type(signature.return_type)} @{name}({', '.join(params)})`
            let prior = external.get(name, declaration)
            if prior != declaration:
                return Err(CodegenError { message: `Conflicting C declarations for {name}` })
            external.set(name, declaration)
    for declaration in external.values():
        sections.append(declaration)
    let constants: map[string, string] = {}
    for operator in ['sadd', 'ssub', 'smul']:
        for ty in ['i8', 'i32', 'i64']:
            sections.append(`declare \{ {ty}, i1 \} @llvm.{operator}.with.overflow.{ty}({ty}, {ty})`)
    for name, record_layout in layouts:
        let types: list[string] = []
        for field in record_layout.fields:
            if not available(field.kind, layouts):
                return Err(CodegenError { message: `Native codegen cannot lower record field type {field.kind}` })
            types.append(llvm_type(field.kind))
        sections.append(`{record_type(name)} = type \{ {', '.join(types)} \}`)
    for unit in units:
        try emit_unit(unit, functions, constants, layouts, sections)
    for name, value in constants:
        sections.append(global_text(name, value))
    sections.append('')
    return Ok('\n'.join(sections))
