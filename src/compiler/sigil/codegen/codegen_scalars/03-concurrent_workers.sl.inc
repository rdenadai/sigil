    fn worker_offset(self, kind: string, index: int64) -> string:
        return `ptrtoint (ptr getelementptr ({self.layouts.element_storage_type(kind)}, ptr null, i32 0, i32 {index}) to i64)`

    fn worker_reply(self, kind: string) -> string:
        let name = `.sigil.worker.reply.{encoding.hex(encoding.utf8(kind))}`
        let inner = sum_parts(kind).get(0)
        let item = (sum_parts(inner).len() == 1 ?
                    `add (i64 {self.worker_offset(kind, 1)}, i64 {self.worker_offset(inner, 1)})` : self.worker_offset(kind, 1))
        self.element_types.add(kind)
        self.native_declarations.set(name, `@{name} = internal constant \{ ptr, i64, i64, i64 \} \{ ptr @{element_operations(kind)}, i64 {self.worker_offset(kind, 1)}, i64 {item}, i64 {self.worker_offset(kind, 2)} \}`)
        return `@{name}`

    fn worker_message(self, kind: string, node: Node) -> Result[string, CodegenError]:
        let name = `.sigil.worker.message.{encoding.hex(encoding.utf8(kind))}`
        if self.native_declarations.get(name) is None:
            let (shape, ends) = try self.worker_shape(kind, node)
            self.element_types.add(kind)
            self.native_declarations.set(name, `@{name} = internal constant \{ ptr, ptr, i8 \} \{ ptr @{element_operations(kind)}, ptr {shape}, i8 {ends ? 1 : 0} \}`)
        return Ok(`@{name}`)

    fn worker_shape(self, kind: string, node: Node, pending: set[string] = {}) -> Result[tuple[string, bool], CodegenError]:
        let family = self.layouts.reference_family(kind)
        if kind in ['none', 'complex'] or scalar(kind) and family == '':
            return Ok(('null', false))
        let name = `.sigil.worker.shape.{encoding.hex(encoding.utf8(kind))}`
        if pending.contains(kind):
            return Ok((`@{name}`, true))
        pending.add(kind)
        let number: int64 = -1
        let fields: list[string] = []
        let offsets: list[string] = []
        let share = 'null'
        let adopt = 'null'
        let ends = false
        if family == 'string':
            number := 0
        else if family in ['list', 'set', 'array', 'map', 'tuple']:
            number := (family in ['list', 'tuple'] ? 2 : family == 'set' ? 3 : family == 'array' ? 4 : 5)
            fields := self.unit.analysis.records.arguments(kind)
            if family == 'array':
                fields := [fields.get(0)]
            for _ in fields:
                offsets.append('0')
        else if family in ['shared_buffer', 'sender', 'receiver', 'matrix']:
            number := family == 'matrix' ? 12 : 10
            let callee = `sigil_{family}_share`
            self.native_declarations.set(callee, `declare ptr @{callee}(ptr)`)
            share := `@{callee}`
            if family in ['sender', 'receiver']:
                ends := true
                adopt := '@sigil_channel_end_adopt'
                self.native_declarations.set('sigil_channel_end_adopt', 'declare void @sigil_channel_end_adopt(ptr)')
        else if self.layouts.enum_layout(kind) is EnumLayout:
            let enumeration = self.layouts.enum_layout(kind)
            if enumeration is not EnumLayout:
                return Err(unsupported(node))
            number := 11
            for variant in enumeration.variants:
                let payload = enumeration.records.get(variant, '')
                fields.append(payload == '' ? 'none' : payload)
                offsets.append('0')
        else if fixed_tuple_kind(kind) or self.layouts.record_layout(kind) is LoweredRecord:
            number := 6
            let layout = self.layouts.record_layout(kind)
            if layout is LoweredRecord:
                for field in layout.fields:
                    fields.append(field.kind)
            else:
                fields := tuple_parts(kind)
            for index in 0..fields.len():
                offsets.append(self.worker_offset(kind, index))
        else if union_parts(kind).len() != 0 and union_parts(kind).len() <= 255:
            number := 9
            fields := union_parts(kind)
            for index in 0..fields.len():
                offsets.append(self.worker_offset(kind, index + 1))
        else if sum_parts(kind).len() != 0:
            fields := sum_parts(kind)
            number := fields.len() == 1 ? 7 : 8
            for index in 0..fields.len():
                offsets.append(self.worker_offset(kind, index + 1))
        else:
            return Err(CodegenError { message: `A value of type '{kind}' cannot go to another worker at {node.token.line}:{node.token.column}` })
        let decorated: list[string] = []
        let only_plain = true
        for index in 0..fields.len():
            let (shape, channel) = try self.worker_shape(fields.get(index), node, pending)
            ends := ends or channel
            only_plain := only_plain and shape == 'null'
            decorated.append(`\{ i64, ptr \} \{ i64 {offsets.get(index)}, ptr {shape} \}`)
        let _ = pending.remove(kind)
        if number in [6, 7, 8, 9] and only_plain:
            return Ok(('null', false))
        let parts = 'null'
        if decorated.len() != 0:
            parts := `@{name}.parts`
            self.native_declarations.set(`{name}.parts`, `{parts} = internal constant [{decorated.len()} x \{ i64, ptr \}] [{', '.join(decorated)}]`)
        self.native_declarations.set(name, `@{name} = internal constant \{ i32, i32, ptr, ptr, ptr \} \{ i32 {number}, i32 {decorated.len()}, ptr {parts}, ptr {share}, ptr {adopt} \}`)
        return Ok((`@{name}`, ends))

    fn worker_channel_call(self, callee: string, kind: string, values: list[Operand], node: Node) -> Result[Operand, CodegenError]:
        if callee == 'sigil_worker_channel':
            let end = tuple_parts(sum_parts(kind).get(0)).get(0)
            let element = self.unit.analysis.records.arguments(end).get(0)
            let message = try self.worker_message(element, node)
            let ty = self.layouts.llvm_type(kind)
            let slot = self.entry_slot(ty)
            self.native_declarations.set(callee, `declare void @{callee}(i32, ptr, ptr)`)
            self.lines.append(`    call void @{callee}(i32 {values.get(0).value}, ptr {message}, ptr {slot})`)
            return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })
        let endpoint = values.get(0)
        let reply = self.worker_reply(task_result(kind))
        let arguments = [`ptr {endpoint.value}`]
        let types = ['ptr']
        if callee == 'sigil_worker_send':
            let message = values.get(1)
            let slot = self.entry_slot(self.layouts.element_storage_type(message.kind))
            let _ = self.retain(endpoint)
            self.store_element(slot, message.kind, self.retain(message))
            arguments.append(`ptr {slot}`)
            types.append('ptr')
        arguments.append(`ptr {reply}`)
        types.append('ptr')
        self.native_declarations.set(callee, `declare ptr @{callee}({', '.join(types)})`)
        let task = self.output(`call ptr @{callee}({', '.join(arguments)})`)
        return Ok(Operand { kind: kind, value: task, owned: true })

    fn worker_module_hooks(self, initializers: list[string]) -> list[string]:
        let start = ['define internal void @.sigil.worker.start() {', 'entry:']
        for initializer in initializers:
            start.append(`    call void {initializer}()`)
        start.append('    ret void')
        start.append('}')
        let slots = self.global_slots.values()
        for index in 0..slots.len():
            let slot = slots.get(slots.len() - index - 1)
            if self.needs_storage(slot.kind):
                self.release_slot(slot)
        self.lines.append('    ret void')
        return [...start, ...self.defined_function('internal void @.sigil.worker.end()', self.lines)]

    fn spawn_worker(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let entry = node.children.get(0)
        let reference = self.kinds.get(key(entry.kind, entry.token, entry.value))
        if reference is not Annotation:
            return Err(unsupported(entry))
        let declared = self.signatures.get(qualified(reference.reference_module, reference.reference_name))
        if declared is not Signature or not self.layouts.available(kind):
            return Err(unsupported(entry))
        let supplied: list[Node] = []
        for index in 1..node.children.len():
            supplied.append(node.children.get(index))
        let call = Node('WorkerEntryCall', declared.name, node.token, supplied)
        let callee = symbol(declared.module_name, declared.name)
        let signature = declared
        let bindings: map[string, string] = {}
        if declared.generics.names.len() != 0:
            let parts = callable_parts(self.resolve_kind(reference.inferred))
            let instance = try self.specialize_function(declared, call, parts.get(parts.len() - 1), callee)
            self.layouts.register_specialization(instance)
            signature := instance.signature
            callee := instance.label
            bindings := instance.bindings
        let start = self.managed_slots.len()
        let arguments = try self.call_arguments(call, signature, signature.module_name, callee, bindings=bindings)
        let parameters = signature.parameter_types
        let input_kind = (parameters.len() == 0 ? 'none' : parameters.len() == 1 ? parameters.get(0) :
                          `tuple[{', '.join(parameters)}]`)
        let result = signature.asynchronous ? task_result(signature.return_type) : signature.return_type
        let worker = sum_parts(kind).get(0)
        let given = self.unit.analysis.records.arguments(worker).get(0)
        let description = try self.worker_entry_description(node, signature, input_kind, result, given)
        let input = self.entry_slot(self.layouts.element_storage_type(input_kind))
        if arguments.len() == 1:
            let value = arguments.get(0)
            self.store_element(input, value.kind, self.retain(value))
        else if arguments.len() > 1:
            let ty = self.layouts.llvm_type(input_kind)
            for index in 0..arguments.len():
                let value = arguments.get(index)
                let address = self.output(`getelementptr inbounds {ty}, ptr {input}, i32 0, i32 {index}`)
                self.store_element(address, value.kind, self.retain(value))
        else:
            self.store_element(input, 'none', '0')
        self.release_temporaries(start)
        self.native_declarations.set('sigil_worker_spawn', 'declare void @sigil_worker_spawn(ptr, ptr, ptr, ptr)')
        let ty = self.layouts.llvm_type(kind)
        let slot = self.entry_slot(ty)
        self.lines.append(`    call void @sigil_worker_spawn(ptr {description}, ptr {callee}, ptr {input}, ptr {slot})`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })

    fn worker_entry_description(self, node: Node, signature: Signature, input: string, result: string, given: string) -> Result[string, CodegenError]:
        let measured = signature.measure_group != ''
        let context = encoding.hex(encoding.utf8(','.join([input, signature.return_type, given, measured ? 'measured' : 'ordinary'])))
        let name = `.sigil.worker.entry.{context}`
        if self.native_declarations.get(name) is None:
            let worker_input = try self.worker_message(input, node)
            let worker_error = 'sigil_module_3_std_10_concurrent_6_worker___WorkerError'
            let output = result == given ? result : `Result[{given}, {worker_error}]`
            let worker_output = try self.worker_message(output, node)
            self.element_types.add(result)
            let prepare = output == result ? 'null' : try self.worker_error_adapter(node, result, `{name}.error`)
            let callback = `{name}.call`
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let arguments: list[string] = []
            if measured:
                arguments.append('i64 -1')
            for index in 0..signature.parameter_types.len():
                let kind = signature.parameter_types.get(index)
                let address = (signature.parameter_types.len() == 1 ? '%input' :
                               emitter.output(`getelementptr inbounds {self.layouts.llvm_type(input)}, ptr %input, i32 0, i32 {index}`))
                arguments.append(`{self.layouts.payload_type(kind)} {emitter.load_element(address, kind)}`)
            let call = `call {self.layouts.llvm_type(signature.return_type)} %function({', '.join(arguments)})`
            if signature.return_type == 'none':
                emitter.lines.append(`    {call}`)
            else:
                emitter.store_element('%output', signature.return_type, emitter.output(call))
            emitter.lines.append('    ret void')
            let header = `internal void @{callback}(ptr %function, ptr %input, ptr %output)`
            self.native_declarations.set(callback, '\n'.join(emitter.defined_function(header, emitter.lines)))
            self.native_declarations.set(name, `@{name} = internal constant \{ ptr, ptr, ptr, ptr, ptr, ptr, ptr, i8, i8 \} \{ ptr @{callback}, ptr @.sigil.worker.start, ptr @.sigil.worker.end, ptr {worker_input}, ptr @{element_operations(result)}, ptr {worker_output}, ptr {prepare}, i8 {signature.asynchronous ? 1 : 0}, i8 {result == given ? 0 : 1} \}`)
        return Ok(`@{name}`)

    fn worker_error_adapter(self, node: Node, kind: string, name: string) -> Result[string, CodegenError]:
        let parts = sum_parts(kind)
        let error_kind = parts.get(1)
        let layout = self.layouts.protocol_layout(error_kind)
        if layout is not LoweredProtocol or layout.slot('message') < 0:
            return Err(unsupported(node))
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        let tag = emitter.output('load i8, ptr %result')
        let failed = emitter.output(`icmp eq i8 {tag}, 0`)
        emitter.lines.append(`    br i1 {failed}, label %failure, label %done`)
        emitter.lines.append('failure:')
        let slot = emitter.output(`getelementptr inbounds {self.layouts.llvm_type(kind)}, ptr %result, i32 0, i32 2`)
        let error = Operand { kind: error_kind, value: emitter.load_element(slot, error_kind), owned: true }
        let message = emitter.retain(emitter.protocol_field_read(error, layout, 'message', 'string'))
        emitter.release(error)
        self.native_declarations.set('sigil_worker_failed', 'declare void @sigil_worker_failed(ptr, ptr)')
        emitter.lines.append(`    call void @sigil_worker_failed(ptr {slot}, ptr {message})`)
        emitter.lines.append('    br label %done')
        emitter.lines.append('done:')
        emitter.lines.append('    ret void')
        let header = `internal void @{name}(ptr %result)`
        self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)
