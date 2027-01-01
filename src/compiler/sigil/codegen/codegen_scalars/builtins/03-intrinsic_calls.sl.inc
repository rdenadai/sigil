    fn declare_native(self, callee: string, result_type: string, parameters: list[string]) -> Result[None, CodegenError]:
        let declaration = `declare {result_type} @{callee}({', '.join(parameters)})`
        if self.native_declarations.get(callee, declaration) != declaration:
            return Err(CodegenError { message: `Conflicting native declarations for {callee}` })
        self.native_declarations.set(callee, declaration)
        return Ok(None)

    # A call of the typed encoding of a row, with the shape of the concrete type of the value.
    fn typed_value_text(self, callee: string, value: Operand, node: Node) -> Result[Operand, CodegenError]:
        let lines: list[string] = []
        let prefix = `.sigil.typed.{encoding.hex(encoding.utf8(value.kind))}`
        let shape = try add_shape(lines, self.constants, prefix, value.kind, self.layouts, self.element_types, {},
                                  self.native_declarations)
        for line in lines:
            self.native_declarations.set(line.slice(0, line.find(' ') ?? line.len()), line)
        let slot = self.entry_slot(self.layouts.element_storage_type(value.kind))
        self.store_element(slot, value.kind, value.value)
        self.native_declarations.set(callee, `declare ptr @{callee}(ptr, ptr)`)
        let result = self.output(`call ptr @{callee}(ptr {shape}, ptr {slot})`)
        return Ok(Operand { kind: 'string', value: result, owned: true })

    fn native_call(self, target: Signature, values: list[Operand], node: Node) -> Result[Operand, CodegenError]:
        let kind = target.return_type
        if kind != 'none' and not self.layouts.available(kind):
            return Err(unsupported(node))
        let callee = target.native_intrinsic
        if node.kind != 'NativeCallable' and callee in ['sigil_tls_connect', 'sigil_tls_listen']:
            callee := self.network_call_target(callee, node)
        if callee.starts_with('sigil_matrix_') and target.module_name == 'std.numbers.matrix':
            return self.matrix_native_call(callee, kind, values, node)
        if callee in ['sigil_worker_channel', 'sigil_worker_send', 'sigil_worker_recv', 'sigil_worker_join']:
            return self.worker_channel_call(callee, kind, values, node)
        if callee.starts_with('sigil_test_scope_'):
            if not self.layouts.testing:
                return Ok(Operand { kind: kind, value: '0' })
            if callee == 'sigil_test_scope_hold' or callee == 'sigil_test_scope_hold_task':
                let release = values.get(0).value
                let target_function = self.output(`extractvalue {CALLABLE_VALUE} {release}, 0`)
                let environment = self.output(`extractvalue {CALLABLE_VALUE} {release}, 1`)
                let runner = callee == 'sigil_test_scope_hold' ? 'sigil_test_scope_release' : 'sigil_test_scope_release_task'
                self.native_declarations.set(runner, `declare void @{runner}(ptr, ptr)`)
                self.native_declarations.set('sigil_test_scope_hold_with',
                                             'declare i64 @sigil_test_scope_hold_with(ptr, ptr, ptr)')
                let held = self.output(`call i64 @sigil_test_scope_hold_with(ptr @{runner}, ptr {target_function}, ptr {environment})`)
                return Ok(Operand { kind: kind, value: held })
        if callee == 'sigil_weak_object':
            let member = sum_parts(kind).get(0)
            if self.layouts.reference_family(member) != 'class':
                return Err(unsupported(node))
            self.native_declarations.set(callee, 'declare ptr @sigil_weak_object(ptr)')
            let cell = values.get(0).value
            let target_object = self.output(`call ptr @sigil_weak_object(ptr {cell})`)
            let present = self.output(`icmp ne ptr {target_object}, null`)
            let ty = self.layouts.llvm_type(kind)
            let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 {present}, 0`)
            let result = self.output(`insertvalue {ty} {tagged}, ptr {target_object}, 1`)
            return Ok(Operand { kind: kind, value: result, owned: true })
        if callee == 'sigil_weak_cell_of' and self.layouts.reference_family(values.get(0).kind) != 'class':
            return Err(unsupported(node))
        if callee == 'sigil_enum_variant_at':
            return self.enum_variant_at(kind, values.get(0).value, node)
        if callee in ['sigil_typed_encoding', 'sigil_typed_text']:
            return self.typed_value_text(callee, values.get(0), node)
        if callee == 'sigil_value_clone':
            return self.copy_value(values.get(0), node)
        if callee in ['sigil_value_hash', 'sigil_value_secret_hash', 'sigil_values_equal']:
            return self.collection_value_operation(callee, values, node)
        if callee == 'sigil_matrix_sorted_quantile':
            # The matrix natives count their call before the kernel runs.
            self.native_declarations.set('sigil_matrix_take_call', 'declare void @sigil_matrix_take_call()')
            self.lines.append('    call void @sigil_matrix_take_call()')
        if callee == 'sigil_can_heapify':
            # Only the built-in scalar orders are guaranteed to run without calling user code.
            let element = list_element(values.get(0).kind)
            let ordered = element in ['byte', 'int8', 'int32', 'int64', 'float32', 'float64', 'char', 'string']
            return Ok(Operand { kind: kind, value: ordered ? 'true' : 'false' })
        let parameters: list[string] = []
        let arguments: list[string] = []
        for value in values:
            if not self.layouts.available(value.kind):
                return Err(unsupported(node))
            let ty = self.layouts.llvm_type(value.kind)
            if (value.kind == 'bool' and callee in ['sigil_sqlite_connection_new', 'sigil_gzip_pack', 'sigil_gzip_problem',
                'sigil_tls_connect', 'sigil_tls_listen', 'sigil_net_connect', 'sigil_net_listen', 'sigil_archive_pack']):
                let flag = self.output(`zext i1 {value.value} to i8`)
                parameters.append('i8')
                arguments.append(`i8 {flag}`)
            else:
                parameters.append(ty)
                arguments.append(`{ty} {value.value}`)
        if callee == 'sigil_task_run_group':
            let fallible = sum_parts(task_result(values.get(0).kind)).len() == 2
            parameters.append('i8')
            arguments.append(fallible ? 'i8 1' : 'i8 0')
        if callee == 'llvm.ctpop' and kind == 'int64':
            callee := 'llvm.ctpop.i64'
        else if callee.starts_with('llvm.'):
            if kind not in ['float32', 'float64']:
                return Err(unsupported(node))
            callee := `{callee}.{kind == 'float32' ? 'f32' : 'f64'}`
        let parts = sum_parts(kind)
        let eventual = task_result(kind)
        let returned_kind = eventual == '' ? kind : eventual
        let eventual_parts = sum_parts(returned_kind)
        let returned = eventual_parts.len() == 2 ? eventual_parts.get(0) : returned_kind
        let option = sum_parts(returned)
        let payload = option.len() == 1 ? option.get(0) : returned
        let listed = list_element(payload)
        let element = listed == '' ? iterator_element(payload) : listed
        let elements = element == '' ? map_parts(payload) : [element]
        for stored in elements:
            self.element_types.add(stored)
            parameters.append('ptr')
            arguments.append(`ptr @{element_operations(stored)}`)
        let aggregate = parts.len() > 0
        let slot = ''
        let ty = self.layouts.llvm_type(kind)
        let result_type = callee in ['sigil_draw_bool', 'sigil_sqlite_finished', 'sigil_regex_match', 'sigil_digest_same',
            'sigil_archive_can_lock', 'sigil_stream_is_silent', 'sigil_task_cancel_requested', 'sigil_task_interrupted', 'sigil_stream_is_secure', 'sigil_listener_is_open'] ? 'i8' : ty
        if aggregate:
            slot := callee.starts_with('sigil_linalg_') ? self.matrix_result_slot(ty) : self.entry_slot(ty)
            parameters.append('ptr')
            arguments.append(`ptr {slot}`)
            result_type := 'void'
        try self.declare_native(callee, result_type, parameters)
        let call = `call {result_type} @{callee}({', '.join(arguments)})`
        let result = ''
        if result_type == 'void':
            self.lines.append(`    {call}`)
            if aggregate:
                result := self.output(`load {ty}, ptr {slot}`)
        else:
            result := self.output(call)
            if result_type == 'i8' and ty == 'i1':
                result := self.output(`icmp ne i8 {result}, 0`)
        return Ok(Operand { kind: kind, value: result, owned: self.needs_storage(kind) })

    fn enum_variant_at(self, kind: string, place: string, node: Node) -> Result[Operand, CodegenError]:
        let enumeration = self.layouts.enum_layout(sum_parts(kind).get(0))
        if enumeration is not EnumLayout:
            return Err(unsupported(node))
        let pointer = 'null'
        let index: int64 = 0
        for variant in enumeration.variants:
            let name = enumeration.records.get(variant, '')
            if name == '':
                continue
            let layout = self.layouts.record_layout(name)
            if layout is not LoweredRecord or layout.fields.len() != 0:
                return Err(unsupported(node))
            let matched = self.output(`icmp eq i64 {place}, {index}`)
            let value = enum_constant(enumeration.name, variant)
            pointer := self.output(`select i1 {matched}, ptr {value}, ptr {pointer}`)
            index += 1
        let present = self.output(`icmp ne ptr {pointer}, null`)
        let ty = self.layouts.llvm_type(kind)
        let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 {present}, 0`)
        let result = self.output(`insertvalue {ty} {tagged}, ptr {pointer}, 1`)
        return Ok(Operand { kind: kind, value: result })
