const EXPORT_INIT = '@.sigil.ffi.initialize'

fn static_field_name(owner: string, member: string) -> string:
    return `{owner}.{member}`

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
    let data = `@{name} = private unnamed_addr constant [{length} x i8] c"{spelling}"`
    if not name.starts_with('.text.'):
        return data
    # A sigil_string with zero owners is immutable and lives for the
    # program's lifetime. Byte length excludes the trailing terminator.
    let cell = `\{ ptr @{name}, i64 {length - 1}, i64 {value.len()}, i64 0, i8 0 \}`
    return `{data}\n@{name}.cell = private constant {STRING_HEADER} {cell}`

fn module_initializer(name: string) -> string:
    return `@.sigil_init_{encoding.hex(encoding.utf8(name))}`

fn tuple_pattern_prefix(pattern: Node) -> int64:
    let count = pattern.children.len()
    return count > 0 and pattern.children.get(count - 1).kind == 'RestPattern' ? count - 1 : count

fn collect_pattern_bindings(pattern: Node, leaves: list[Node]) -> None:
    if pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'RestPattern'] and pattern.value != '_':
        leaves.append(pattern)
    else:
        for child in pattern.children:
            collect_pattern_bindings(child, leaves)

fn executable_module_statement(node: Node) -> bool:
    return (node.kind in ['AssignmentExpression', 'DestructuringAssignment', 'CallExpression', 'IndexedCall',
                          'ClassMemberAccess', 'ReceiverMember', 'CoalesceExpression', 'ComptimeExpression', 'SafeMemberExpression', 'TernaryExpression'] or
            node.kind == 'UnaryExpression' and node.token.kind in ['++', '--'])

fn source_declaration(parsed: Node) -> Node:
    let subject = parsed
    let attributes = ['DerivedAttribute', 'ReprAttribute', 'FinishesAttribute']
    loop subject.kind in attributes or subject.kind == 'ExportDeclaration' and subject.value == 'declaration':
        subject := subject.children.get(subject.kind in attributes ? 1 : 0)
    return subject

fn module_initialization(unit: CompileUnit) -> list[Node]:
    let eager: list[Node] = []
    let ordered: list[Node] = []
    for parsed in unit.nodes:
        let node = source_declaration(parsed)
        if (node.kind == 'FunctionDeclaration' and
            (node.value.starts_with('.decorator.class.') or node.value.starts_with('.decorator.factory.'))):
            ordered.append(Node('SpecializationRegistrations', node.value, node.token, []))
            continue
        if node.kind in ['ConstantDeclaration', 'VariableDeclaration', 'DestructuringDeclaration'] or executable_module_statement(node):
            ordered.append(node)
        if node.kind == 'ClassDeclaration':
            let layout = unit.analysis.classes.get(unit.analysis.records.class_types.get(node.value, ''))
            if layout is not ClassLayout:
                continue
            for member in node.children:
                let field = layout.static_fields.get(member.value)
                if member.kind != 'ClassAttribute' or field is not ClassField:
                    continue
                let children = [Node('TypeAnnotation', field.kind, member.token, [])]
                if field.initialized:
                    let index = member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                    children.append(member.children.get(index))
                let declaration = Node('StaticFieldDeclaration', static_field_name(layout.name, member.value), member.token, children)
                if field.eager:
                    eager.append(declaration)
                else:
                    ordered.append(declaration)
    for node in ordered:
        eager.append(node)
    return eager

fn register_globals(unit: CompileUnit, nodes: list[Node], layouts: LoweredTypes,
                    globals: map[string, StorageSlot], sections: list[string]) -> Result[None, CodegenError]:
    let types: map[string, string] = {}
    for binding in unit.analysis.bindings:
        if binding.scope == 'module':
            types.set(binding.name, binding.type_name)
    let bindings: list[Node] = []
    for node in nodes:
        if node.kind == 'DestructuringDeclaration':
            collect_pattern_bindings(node.children.get(1), bindings)
        else if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'StaticFieldDeclaration'] and node.value != '_':
            bindings.append(node)
    for node in bindings:
        let kind = node.kind == 'StaticFieldDeclaration' ? node.children.get(0).value : types.get(node.value, '')
        if kind != 'none' and not layouts.available(kind):
            return Err(unsupported(node))
        let name = qualified(unit.analysis.module_name, node.value)
        let address = `@.sigil_global_{encoding.hex(encoding.utf8(name))}`
        globals.set(name, StorageSlot { kind: kind, address: address })
        let storage = layouts.worker_program ? 'thread_local global' : 'global'
        sections.append(`{address} = internal {storage} {layouts.payload_type(kind)} zeroinitializer`)
    return Ok(None)

fn list_runtime() -> list[string]:
    return ['%sigil.type_ops = type { i64, i64, i8, ptr, ptr, ptr, ptr, ptr, ptr, ptr, i8 }',
            'declare ptr @sigil_list_new(ptr, ptr, i64)',
            'declare ptr @sigil_list_copy_frozen(ptr)',
            'declare void @sigil_list_retain(ptr)', 'declare void @sigil_list_release(ptr)',
            'declare i64 @sigil_list_len(ptr)', 'declare i8 @sigil_list_equals(ptr, ptr)',
            'declare i8 @sigil_list_get(ptr, i64, ptr)', 'declare i8 @sigil_list_get_or(ptr, i64, ptr)',
            'declare i8 @sigil_list_set(ptr, i64, ptr)', 'declare i8 @sigil_list_insert(ptr, i64, ptr)',
            'declare i8 @sigil_list_append(ptr, ptr)', 'declare i8 @sigil_list_contains(ptr, ptr)',
            'declare i8 @sigil_list_pop(ptr, i64, ptr)', 'declare i8 @sigil_list_pop_last(ptr, ptr)',
            'declare i8 @sigil_list_pop_first(ptr, ptr)', 'declare i8 @sigil_list_clear(ptr)',
            'declare i8 @sigil_list_reverse(ptr)', 'declare ptr @sigil_list_order(i8)',
            'declare i8 @sigil_list_sort(ptr, i8, i8)', 'declare i8 @sigil_list_sort_by(ptr, ptr, i8)',
            'declare i8 @sigil_list_sort_keys(ptr, ptr, ptr, ptr, ptr, ptr, i8)']

fn text_runtime() -> list[string]:
    return ['declare i64 @sigil_string_scalar_length(ptr)', 'declare ptr @sigil_string_slice(ptr, i64, i64)',
            'declare i64 @sigil_string_next_scalar(ptr, i64, ptr)',
            'declare ptr @sigil_string_repeat(ptr, i64)', 'declare ptr @sigil_string_pad_start(ptr, i64, i32)',
            'declare ptr @sigil_string_pad_end(ptr, i64, i32)', 'declare ptr @sigil_string_trim(ptr)',
            'declare ptr @sigil_string_trim_start(ptr)', 'declare ptr @sigil_string_trim_end(ptr)',
            'declare ptr @sigil_string_lower(ptr)', 'declare ptr @sigil_string_upper(ptr)',
            'declare i8 @sigil_string_contains(ptr, ptr)', 'declare i8 @sigil_string_starts_with(ptr, ptr)',
            'declare i8 @sigil_string_ends_with(ptr, ptr)', 'declare i64 @sigil_string_find(ptr, ptr)',
            'declare i64 @sigil_string_find_last(ptr, ptr)', 'declare ptr @sigil_string_split(ptr, ptr, ptr)',
            'declare i8 @sigil_string_split_once(ptr, ptr, ptr)',
            'declare ptr @sigil_string_lines(ptr, ptr)', 'declare ptr @sigil_string_replace(ptr, ptr, ptr)',
            'declare ptr @sigil_string_join(ptr, ptr)', 'declare ptr @sigil_char_lower_text(i32)',
            'declare ptr @sigil_char_upper_text(i32)', 'declare i8 @sigil_char_is_letter(i32)',
            'declare i8 @sigil_char_is_digit(i32)', 'declare i8 @sigil_char_is_space(i32)',
            'declare ptr @sigil_float_fixed(double, i64)']

fn array_runtime() -> list[string]:
    return ['declare ptr @sigil_array_new(ptr, ptr, i64)', 'declare ptr @sigil_array_new_unset(ptr, i64)',
            'declare void @sigil_array_put(ptr, i64, ptr)', 'declare ptr @sigil_array_copy_frozen(ptr)',
            'declare void @sigil_array_retain(ptr)', 'declare void @sigil_array_release(ptr)',
            'declare i64 @sigil_array_len(ptr)', 'declare i8 @sigil_array_get(ptr, i64, ptr)',
            'declare ptr @sigil_array_data(ptr) nounwind willreturn memory(argmem: read)',
            'declare i8 @sigil_array_get_or(ptr, i64, ptr)', 'declare i8 @sigil_array_set(ptr, i64, ptr)',
            'declare i8 @sigil_array_contains(ptr, ptr)', 'declare i8 @sigil_array_equals(ptr, ptr)']

fn register_unit(unit: CompileUnit, functions: map[string, Signature], layouts: LoweredTypes, is_entry: bool, omit_main: bool) -> Result[None, CodegenError]:
    for signature in unit.analysis.signatures:
        if unit.analysis.tests.get(signature.name) is not None or omit_main and signature.name == 'main':
            continue
        if signature.native_intrinsic != '' or signature.generics.names.len() != 0:
            functions.set(qualified(unit.analysis.module_name, signature.name), signature)
            continue
        if not direct_signature(signature, layouts):
            return Err(CodegenError { message: `Native codegen has no lowering for signature of {signature.name}` })
        if signature.name == 'main' and not supported_main_result(signature.return_type):
            return Err(CodegenError { message: 'Native codegen cannot lower this main result' })
        if signature.name == 'main' and not is_entry:
            return Err(CodegenError { message: `Only the entry module can declare main: '{unit.filename}'` })
        for parameter in signature.parameter_types:
            if parameter != 'none' and not layouts.available(parameter):
                return Err(CodegenError { message: `Native codegen cannot lower parameter type {parameter}` })
        functions.set(qualified(unit.analysis.module_name, signature.name), signature)
    return Ok(None)

fn method_dispatch_symbol(receiver: string, name: string, arguments: list[string], from_super: bool) -> string:
    let mode = from_super ? 'super' : 'virtual'
    let suffix = encoding.hex(encoding.utf8(', '.join(arguments)))
    return class_symbol(receiver, `{mode}.{name}.{suffix}`)

fn direct_signature(signature: Signature, layouts: LoweredTypes) -> bool:
    return signature.generics.names.len() == 0 and supported_body_signature(signature, layouts)

fn suspending_default(effects: set[string]) -> bool:
    return effects.len() > 1 or effects.len() == 1 and not effects.contains('Blocking')

fn user_effects(signature: Signature) -> bool:
    for effects in signature.inherited_defaults:
        if suspending_default(effects):
            return true
    for requirement in signature.effects:
        if requirement != 'Blocking':
            return true
    return false

fn has_callable_user_effects(kind: string) -> bool:
    for requirement in callable_effects(kind):
        if requirement != 'Blocking':
            return true
    return false

fn supported_body_signature(signature: Signature, layouts: LoweredTypes) -> bool:
    if user_effects(signature) and (signature.asynchronous or signature.c_import_name != '' or signature.c_export_name != ''):
        return false
    return signature.return_type == 'none' or layouts.available(signature.return_type)

fn supported_method_signature(signature: Signature, layouts: LoweredTypes) -> bool:
    if user_effects(signature) and signature.generator_element != '':
        return false
    return supported_body_signature(signature, layouts)

fn emit_record_type(layout: LoweredRecord, layouts: LoweredTypes) -> Result[string, CodegenError]:
    let types: list[string] = []
    for field in layout.fields:
        if field.kind != 'none' and not layouts.available(field.kind):
            return Err(CodegenError { message: `Native codegen cannot lower record field type {field.kind}` })
        types.append(layouts.payload_type(field.kind))
    return Ok(`{record_type(layout.name)} = type \{ {', '.join(types)} \}`)

fn emit_class(unit: CompileUnit, layout: LoweredClass, functions: map[string, Signature], constants: map[string, string],
              layouts: LoweredTypes, element_types: set[string], native_declarations: map[string, string],
              globals: map[string, StorageSlot], sections: list[string], type_declarations: list[string]) -> Result[None, CodegenError]:
    let types = ['i64', 'ptr', 'i64']
    for field in layout.fields:
        if field.kind != 'none' and not layouts.available(field.kind):
            return Err(unsupported(field.node))
        types.append(layouts.payload_type(field.kind))
    type_declarations.append(`{class_type(layout.source.name)} = type \{ {', '.join(types)} \}`)
    if layout.equality_root == layout.source.name:
        sections.append(`{class_symbol(layout.source.name, 'equality_root')} = private constant i8 0`)
    for field in layout.source.fields.values():
        if field.initialized:
            let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
            for line in try emitter.lower_field_default(layout, field):
                sections.append(line)
    for method in layout.source.methods.values():
        let required = layout.source.precondition_owners.get(method.signature.name, '')
        if method.signature.generics.names.len() == 0 and layout.projections.get(required, required) == layout.source.name:
            let checks = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
            for line in try checks.lower_virtual_precondition(layout, method):
                sections.append(line)
        if not method.is_static and has_method_postcondition(method.signature):
            let checks = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
            for line in try checks.lower_virtual_postcondition(layout, method):
                sections.append(line)
        if method.is_abstract or method.signature.generics.names.len() != 0:
            continue
        if not supported_method_signature(method.signature, layouts):
            return Err(unsupported(method.node))
        for parameter in method.signature.parameter_types:
            if parameter != 'none' and not layouts.available(parameter):
                return Err(unsupported(method.node))
        let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
        for line in try emitter.lower_method(layout, method):
            sections.append(line)
    if not layout.source.is_abstract:
        let factory = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
        for line in try factory.lower_factory(layout):
            sections.append(line)
        let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
        for line in emitter.lower_destroy(layout):
            sections.append(line)
        for line in emitter.lower_vtable(layout):
            sections.append(line)
        let snapshot = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
        for line in snapshot.lower_class_copy(layout):
            sections.append(line)
    return Ok(None)

fn emit_unit(unit: CompileUnit, functions: map[string, Signature], constants: map[string, string],
             layouts: LoweredTypes, element_types: set[string],
             native_declarations: map[string, string], globals: map[string, StorageSlot],
             initializers: list[string], declarations: list[Node], sections: list[string], omit_main: bool) -> Result[None, CodegenError]:
    if declarations.len() != 0:
        let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
        let lowered = try emitter.lower_globals(declarations, module_initializer(unit.analysis.module_name))
        for line in lowered:
            sections.append(line)
    for layout in unit.analysis.records.ordered:
        if layout.invariants.len() != 0 and layout.generics.names.len() == 0:
            let name = qualified(unit.analysis.module_name, `.record.invariant.{layout.name}`)
            let invariant = functions.get(name)
            if invariant is not Signature:
                return Err(CodegenError { message: `Missing invariant for {layout.source_name}` })
            let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
            for line in try emitter.lower(invariant, false, []):
                sections.append(line)
    let nodes: list[Node] = []
    for parsed in unit.nodes:
        nodes.append(parsed)
    for generated in unit.analysis.generated_functions:
        nodes.append(generated)
    for parsed in nodes:
        if parsed.kind in ['ImportStatement', 'ModuleDeclaration', 'RecordDeclaration'] or parsed.kind == 'ExportDeclaration' and parsed.value == 'names':
            continue
        let declaration = source_declaration(parsed)
        let node = declaration.kind == 'ExternWrapper' ? declaration.children.get(declaration.children.len() - 1) : declaration
        if node.kind in ['RecordDeclaration', 'RefinementDeclaration', 'EnumDeclaration', 'TypeAliasDeclaration', 'ProtocolDeclaration', 'ExternDeclaration', 'TestDeclaration', 'EffectDeclaration',
                        'ConstantDeclaration', 'VariableDeclaration', 'DestructuringDeclaration', 'LiteralDeclaration'] or executable_module_statement(node):
            continue
        if node.kind == 'ClassDeclaration':
            let name = unit.analysis.records.class_types.get(node.value, '')
            if not layouts.is_class_template(name) and layouts.object_layout(name) is None:
                return Err(unsupported(node))
            continue
        if omit_main and node.kind == 'MainDeclaration':
            continue
        # The body of a test with rows or fixtures is a function, which only a test binary has.
        if not layouts.testing and test_body(node.value):
            continue
        if node.kind not in ['FunctionDeclaration', 'MainDeclaration']:
            return Err(unsupported(node))
        let signature = functions.get(qualified(unit.analysis.module_name, node.value))
        if signature is not Signature:
            return Err(unsupported(node))
        if signature.proof_only or signature.generics.names.len() != 0:
            continue
        # Source parameters participate in body checking. The C entry
        # point only supplies argc/argv to std.system.env.
        if node.kind == 'MainDeclaration' and signature.parameters.len() != 0:
            return Err(unsupported(node))
        let initialize_environment = functions.get(qualified('std.system.env', 'args')) is Signature
        let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, native_declarations, globals)
        let lowered = signature.asynchronous ? try emitter.lower_async(signature, initialize_environment, initializers) :
            try emitter.lower(signature, initialize_environment, initializers)
        for line in lowered:
            sections.append(line)
    return Ok(None)

fn test_body(name: string) -> bool:
    return name.starts_with('.table.') or name.starts_with('.inject.') and name.ends_with('.testbody')

export fn emit_scalar_ir(units: list[CompileUnit], library: bool = false, test_cases: list[Signature] = [],
                         sanitize: bool = false, coverage: Option[CoveragePlan] = None) -> Result[string, CodegenError]:
    let functions: map[string, Signature] = {}
    let layouts = LoweredTypes(units)
    let last = units.len() - 1
    let testing = test_cases.len() != 0
    layouts.testing := testing
    layouts.coverage := coverage
    for index in 0..units.len():
        try register_unit(units.get(index), functions, layouts, index == last, index == last and testing)
    if last < 0:
        return Err(CodegenError { message: 'Native codegen requires an entry source' })
    let entry = units.get(last)
    let script: Option[Signature] = None
    let exports = c_exports(units)
    let entry_function = functions.get(qualified(entry.analysis.module_name, 'main'))
    if library and entry_function is Signature:
        return Err(CodegenError { message: 'A library for C cannot declare main. Please remove main from the library.' })
    if not library and not testing and entry_function is None:
        for node in entry.nodes:
            if executable_module_statement(node):
                script := Signature('main', node.token, [], [], 'none', [], GenericParameters())
                break
        # A linked host can provide main and invoke any exported C entry point.
        if script is None and exports.len() == 0:
            let filename = path.name(entry.filename)
            let tick = '`'
            let message = `'{filename}' has nothing to run: it has no {tick}fn main(){tick} and no top-level statements`
            for node in entry.nodes:
                if node.kind == 'TestDeclaration':
                    message := `{message}; run its tests with {tick}sigil test {filename}{tick}`
                    break
            return Err(CodegenError { message: message })
    # LLVM must see sized types before parsing instructions that access their fields.
    let type_declarations: list[string] = []
    let sections = ['', global_text('.integer_overflow', 'integer overflow'),
                    global_text('.compound_option_none', 'compound assignment to None'),
                    global_text('.abs_overflow', 'abs: integer overflow'),
                    global_text('.zero_divisor', 'division by zero'),
                    global_text('.negative_exponent', 'integer power with a negative exponent'),
                    global_text('.invalid_shift', 'the shift count is negative, or not less than the number of bits'),
                    global_text('.invalid_byte_cast', 'the value does not fit byte'),
                    global_text('.invalid_int_cast', 'the parsed value does not fit the integer type'),
                    global_text('.invalid_string_char', 'char: the string does not hold exactly one character'),
                    global_text('.invalid_float_cast', 'the float value does not fit the integer type'),
                    global_text('.narrow_int8', 'the value does not fit int8'),
                    global_text('.narrow_int32', 'the value does not fit int32'),
                    global_text('.invalid_char', 'char: the value is not a Unicode scalar value'),
                    global_text('.out_of_memory', 'out of memory'),
                    global_text('.zero_step', 'the step of a range is zero'),
                    global_text('.reduction_changed', 'cannot change a collection while sum, min, max, some or every reads it'),
                    'declare void @sigil_trap_report(ptr, ptr, i64)', 'declare void @sigil_stop(i32)',
                    'declare void @sigil_runtime_error(ptr, i64, i64, i32, ptr, i64)',
                    'declare void @sigil_out_of_memory()',
                    'declare void @sigil_stack_watch()', 'declare void @sigil_env_start(i32, ptr)',
                    'declare void @sigil_assert_fail(ptr)',
                    'declare void @sigil_print_i32(i32)', 'declare void @sigil_print_i64(i64)',
                    'declare void @sigil_print_bool(i32)', 'declare void @sigil_print_char(i32)',
                    'declare void @sigil_print_f32(float)', 'declare void @sigil_print_f64(double)',
                    'declare void @sigil_print_string(ptr)', 'declare void @sigil_string_release(ptr)',
                    'declare void @sigil_string_retain(ptr)', 'declare ptr @sigil_string_concat(ptr, i64)',
                    'declare ptr @sigil_ffi_cstring(ptr)', 'declare ptr @sigil_ffi_string(ptr)',
                    'declare i32 @sigil_string_compare(ptr, ptr)', 'declare i8 @sigil_string_equals(ptr, ptr)',
                    'declare i8 @sigil_string_to_scalar(ptr, ptr)',
                    'declare i32 @sigil_parse_i32_value(ptr, ptr, i64)', 'declare i64 @sigil_parse_i64_value(ptr, ptr, i64)',
                    'declare float @sigil_parse_f32_value(ptr, ptr, i64)', 'declare double @sigil_parse_f64_value(ptr, ptr, i64)',
                    'declare i32 @sigil_parse_bool_value(ptr, ptr, i64)',
                    'declare ptr @sigil_string_from_scalar(i32)',
                    'declare ptr @sigil_format_bool(i32)', 'declare ptr @sigil_format_i32(i32)',
                    'declare ptr @sigil_format_i64(i64)', 'declare ptr @sigil_format_f32(float)',
                    'declare ptr @sigil_format_f64(double)']
    let external: map[string, string] = { 'free': 'declare void @free(ptr)', 'calloc': 'declare ptr @calloc(i64, i64)' }
    # Erased Object references can occur even without local classes.
    if testing:
        # Cycle detection traces releases without changing the live reference counts.
        sections.append('declare void @sigil_class_retain(ptr)')
        sections.append('declare void @sigil_class_release(ptr)')
        external.set('sigil_test_object_begins', 'declare void @sigil_test_object_begins(ptr, ptr)')
        external.set('sigil_test_object_ends', 'declare void @sigil_test_object_ends(ptr)')
    else:
        for line in class_counts():
            sections.append(line)
    if layouts.has_classes():
        for line in class_runtime():
            sections.append(line)
    if layouts.has_protocols():
        sections.append(global_text('.protocol_field_write', 'a record field cannot be assigned through a protocol'))
        sections.append(global_text('.protocol_self_mismatch', 'the two values of a protocol method have different types'))
        for line in protocol_runtime():
            sections.append(line)
    sections.append('declare ptr @sigil_tuple_new(ptr, ptr, i64)')
    sections.append('declare void @sigil_tuple_retain(ptr)')
    sections.append('declare void @sigil_tuple_release(ptr)')
    sections.append('declare i64 @sigil_tuple_len(ptr)')
    sections.append('declare i8 @sigil_tuple_get(ptr, i64, ptr)')
    sections.append('declare i8 @sigil_tuple_contains(ptr, ptr)')
    sections.append('declare ptr @sigil_tuple_tail(ptr)')
    sections.append('declare i8 @sigil_tuple_equals(ptr, ptr)')
    sections.append('declare i64 @sigil_tuple_hash(ptr)')
    sections.append('declare i32 @sigil_tuple_order(ptr, ptr, ptr)')
    sections.append('declare void @sigil_range_retain(ptr)')
    sections.append('declare void @sigil_range_release(ptr)')
    sections.append('declare i8 @sigil_range_equals(ptr, ptr)')
    sections.append('declare i8 @sigil_range_equals_i64(ptr, ptr)')
    sections.append('declare i64 @sigil_range_hash(ptr)')
    sections.append('declare i64 @sigil_range_hash_i64(ptr)')
    if layouts.file_handles.len() != 0:
        sections.append('declare void @sigil_file_retain(ptr)')
        sections.append('declare void @sigil_file_release(ptr)')
    for signature in functions.values():
        let name = signature.c_import_name
        if name != '':
            let params: list[string] = []
            for kind in signature.parameter_types:
                params.append(c_parameter_type(kind))
            if signature.c_variadic:
                params.append('...')
            let declaration = `declare {c_return_type(signature.return_type)} @{name}({', '.join(params)})`
            let prior = external.get(name, declaration)
            if prior != declaration:
                return Err(CodegenError { message: `Conflicting C declarations for {name}` })
            external.set(name, declaration)
    for declaration in list_runtime():
        sections.append(declaration)
    for declaration in array_runtime():
        sections.append(declaration)
    for declaration in hashed_runtime():
        sections.append(declaration)
    for declaration in text_runtime():
        sections.append(declaration)
    for instruction in list_access_ir():
        sections.append(instruction)
    let constants: map[string, string] = {}
    for operator in ['sadd', 'ssub', 'smul']:
        for ty in ['i8', 'i32', 'i64']:
            sections.append(`declare \{ {ty}, i1 \} @llvm.{operator}.with.overflow.{ty}({ty}, {ty})`)
    for operator in ['uadd', 'usub', 'umul']:
        sections.append(`declare \{ i8, i1 \} @llvm.{operator}.with.overflow.i8(i8, i8)`)
    let element_types: set[string] = {}
    let globals: map[string, StorageSlot] = {}
    let initializers: list[string] = []
    let module_steps: map[string, list[Node]] = {}
    let registrations: map[string, list[string]] = {}
    for unit in units:
        let nodes = module_initialization(unit)
        module_steps.set(unit.analysis.module_name, nodes)
        for node in nodes:
            if node.kind == 'SpecializationRegistrations':
                registrations.set(symbol(unit.analysis.module_name, node.value), [])
        if nodes.len() != 0:
            try register_globals(unit, nodes, layouts, globals, sections)
            initializers.append(module_initializer(unit.analysis.module_name))
    if layouts.worker_program:
        let hooks = ScalarFunction(entry, functions, constants, layouts, element_types, external, globals)
        for line in hooks.worker_module_hooks(initializers):
            sections.append(line)
    let entry_steps = exports.len() == 0 ? initializers : [EXPORT_INIT]
    for unit in units:
        let steps = module_steps.get(unit.analysis.module_name, [])
        let failure = match emit_unit(unit, functions, constants, layouts, element_types, external, globals, entry_steps, steps, sections, testing and unit.filename == entry.filename):
            Ok(_) => ''
            Err(problem) => problem.message
        if failure != '':
            return Err(CodegenError { message: `{unit.filename}: {failure}` })
    if testing:
        let environment = functions.get(qualified('std.system.env', 'args')) is Signature
        for index in 0..test_cases.len():
            let signature = test_cases.get(index)
            let emitter = ScalarFunction(entry, functions, constants, layouts, element_types, external, globals)
            emitter.specialized_label := test_case_name(index)
            let lowered = signature.asynchronous ? try emitter.lower_async(signature, false, []) :
                try emitter.lower(signature, false, [])
            for line in lowered:
                sections.append(line)
            if signature.parameters.len() != 0:
                for parameter in 0..signature.parameters.len():
                    let generator = signature.test_generators.get(parameter)
                    if generator is Signature:
                        let body = ScalarFunction(entry, functions, constants, layouts, element_types, external, globals)
                        body.specialized_label := `{emitter.specialized_label}.generator.{parameter}`
                        for line in try body.lower(generator, false, []):
                            sections.append(line)
                let wrapper = try property_wrapper(emitter.specialized_label, index, signature, layouts, constants, external, element_types)
                for line in wrapper:
                    sections.append(line)
        let sites = coverage is CoveragePlan ? coverage.slots : int64(-1)
        for line in test_dispatch(test_cases, environment, entry_steps, external, sites=sites):
            sections.append(line)
    if script is Signature:
        let environment = functions.get(qualified('std.system.env', 'args')) is Signature
        let emitter = ScalarFunction(entry, functions, constants, layouts, element_types, external, globals)
        let lowered = script.asynchronous ? try emitter.lower_async(script, environment, entry_steps) :
            try emitter.lower(script, environment, entry_steps)
        for line in lowered:
            sections.append(line)
    let next_record: int64 = 0
    let next_class: int64 = 0
    let next_specialized: int64 = 0
    let next_default: int64 = 0
    let next_method_target: int64 = 0
    let next_dispatch: int64 = 0
    let dispatched_values: int64 = 0
    loop (next_record < layouts.pending_records.len() or next_class < layouts.pending_objects.len() or
          next_specialized < layouts.specializations.len() or next_default < layouts.defaults.len() or
          next_method_target < layouts.pending_method_targets.len() or next_dispatch < layouts.pending_dispatches.len() or
          layouts.pending_dispatches.len() != 0 and dispatched_values != layouts.function_values.len()):
        if next_record < layouts.pending_records.len():
            let layout = layouts.pending_records.get(next_record)
            next_record += 1
            type_declarations.append(try emit_record_type(layout, layouts))
            continue
        if next_class < layouts.pending_objects.len():
            let layout = layouts.pending_objects.get(next_class)
            next_class += 1
            let unit = layouts.modules.get(layout.source.module_name)
            if unit is not CompileUnit:
                return Err(unsupported(layout.source.node))
            if registrations.len() != 0 and layout.bindings.len() != 0:
                let name = `.decorator.class.{layout.source.node.value}`
                let calls = registrations.get(symbol(unit.analysis.module_name, name))
                if calls is list[string]:
                    let target = functions.get(qualified(unit.analysis.module_name, name))
                    if target is not Signature:
                        return Err(unsupported(layout.source.node))
                    let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, external, globals)
                    calls.append(try emitter.class_registration_call(layout, target))
            let failure = match emit_class(unit, layout, functions, constants, layouts, element_types, external, globals, sections, type_declarations):
                Ok(_) => ''
                Err(issue) => issue.message
            if failure != '':
                return Err(CodegenError { message: `{unit.filename}: {failure}` })
            continue
        if next_specialized < layouts.specializations.len():
            let specialized = layouts.specializations.get(next_specialized)
            next_specialized += 1
            let unit = layouts.modules.get(specialized.signature.module_name)
            if unit is not CompileUnit:
                return Err(CodegenError { message: `No source module for specialization of {specialized.signature.name}` })
            let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, external, globals)
            if registrations.len() != 0 and specialized.method is None:
                let name = `.decorator.factory.{specialized.signature.name}`
                let calls = registrations.get(symbol(unit.analysis.module_name, name))
                if calls is list[string]:
                    let target = functions.get(qualified(unit.analysis.module_name, name))
                    if target is not Signature:
                        return Err(unsupported(unit.nodes.get(0)))
                    calls.append(emitter.factory_registration_call(specialized, target))
            for line in try emitter.lower_specialization(specialized):
                sections.append(line)
            continue
        if next_method_target < layouts.pending_method_targets.len():
            let target = layouts.pending_method_targets.get(next_method_target)
            next_method_target += 1
            let emitter = ScalarFunction(entry, functions, constants, layouts, element_types, external, globals)
            try emitter.resolve_method_target(target)
            continue
        # The dispatch of function values comes last, and again when a routine
        # that it needed made another function value.
        if next_default >= layouts.defaults.len():
            if next_dispatch >= layouts.pending_dispatches.len():
                next_dispatch := 0
            if next_dispatch == 0:
                dispatched_values := layouts.function_values.len()
            let pending = layouts.pending_dispatches.get(next_dispatch)
            next_dispatch += 1
            let unit = layouts.modules.get(pending.routine.module_name)
            if unit is not CompileUnit:
                return Err(CodegenError { message: 'No source module for a function value call' })
            let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, external, globals)
            let failure = match emitter.define_value_dispatch(pending):
                Ok(_) => ''
                Err(issue) => issue.message
            if failure != '':
                return Err(CodegenError { message: `{unit.filename}: {failure}` })
            continue
        let default = layouts.defaults.get(next_default)
        next_default += 1
        let unit = layouts.modules.get(default.scope)
        if unit is not CompileUnit:
            return Err(CodegenError { message: `No source module for argument default in {default.scope}` })
        let emitter = ScalarFunction(unit, functions, constants, layouts, element_types, external, globals)
        for line in try emitter.lower_default(default):
            sections.append(line)
    # The worklist has now discovered every concrete class, including
    # classes first referenced by a method or a generic specialization.
    for target, calls in registrations:
        sections.append(`define internal void {target}.registrations() \{`)
        sections.append('entry:')
        for call in calls:
            sections.append(call)
        sections.append('    ret void')
        sections.append('}')
    for dispatch in layouts.method_dispatches:
        let emitter = ScalarFunction(entry, functions, constants, layouts, element_types, external, globals)
        for line in emitter.emit_method_dispatch(dispatch):
            sections.append(line)
    # All generic specializations have now registered their concrete
    # classes. Match the projected ancestor, including its type arguments.
    for kind in layouts.protocol_class_tests:
        let check = class_symbol(kind, 'protocol_type_test')
        sections.append(`define internal i1 {check}(ptr %table) \{`)
        let matches = 'false'
        let index: int64 = 0
        for candidate in layouts.pending_objects:
            if candidate.source.is_abstract or not candidate.source.order.contains(kind):
                continue
            let table = class_symbol(candidate.source.name, 'vtable')
            sections.append(`    %is{index} = icmp eq ptr %table, {table}`)
            sections.append(`    %seen{index} = or i1 {matches}, %is{index}`)
            matches := `%seen{index}`
            index += 1
        sections.append(`    ret i1 {matches}`)
        sections.append('}')
    if layouts.witnesses.len() != 0:
        let witnesses = ScalarFunction(units.get(last), functions, constants, layouts, element_types, external, globals)
        try witnesses.emit_protocol_witnesses(sections)
    if layouts.text_types.len() != 0:
        let text = ScalarFunction(units.get(last), functions, constants, layouts, element_types, external, globals)
        try text.emit_text_printers(sections)
    if element_types.len() > 0:
        let operations = ScalarFunction(units.get(last), functions, constants, layouts, element_types, external, globals)
        for kind in element_types:
            operations.emit_element_operations(kind)
        for line in operations.lines:
            sections.append(line)
    if layouts.enums.len() != 0:
        for line in enum_runtime():
            sections.append(line)
        emit_enum_constants(layouts, sections)
    if library:
        for name in ['sigil_process_wait_for_stop', 'sigil_process_finish_within']:
            if external.get(name) is string:
                let method = name.slice('sigil_process_'.len(), name.len())
                return Err(CodegenError { message: `a library for C cannot call process.{method}: the signals and the end belong to the C program.` })
        internalize_library(sections)
    if exports.len() != 0:
        try emit_export_initializer(sections, initializers, external, layouts.worker_program)
        for signature in exports:
            emit_c_export(sections, signature, layouts)
    # Text and element helpers can inspect payloads of variants that
    # were never constructed in the program. Emit those concrete record
    # bodies as well, including new dependencies discovered in their fields.
    loop next_record < layouts.pending_records.len():
        let layout = layouts.pending_records.get(next_record)
        next_record += 1
        type_declarations.append(try emit_record_type(layout, layouts))
    for declaration in external.values():
        sections.append(declaration)
    let has_literals = false
    for name, value in constants:
        sections.append(global_text(name, value))
        has_literals := has_literals or name.starts_with('.text.')
    if has_literals:
        # Sanitized tests call the runtime to detect missing or duplicate
        # releases. The external sanitizer can replace this identity
        # function in saved IR using the same hook as the Python backend.
        if sanitize:
            sections.append('declare ptr @sigil_string_literal(ptr)')
        else:
            sections.append('define internal ptr @sigil_string_literal(ptr %literal) alwaysinline {\n    ret ptr %literal\n}')
    let cursor_arc = false
    for section in sections:
        if section.contains('@sigil_iterator_retain(') or section.contains('@sigil_iterator_release('):
            cursor_arc := true
            break
    if cursor_arc:
        sections.append('declare void @sigil_iterator_retain(ptr)')
        sections.append('declare void @sigil_iterator_release(ptr)')
    sections.set(0, '\n'.join(type_declarations))
    sections.append('')
    return Ok('\n'.join(sections))
