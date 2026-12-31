    fn lower_generator(self, signature: Signature, label: string, receiver: string = '') -> Result[list[string], CodegenError]:
        self.generator_kind := self.resolve_kind(signature.generator_element)
        self.returns := `Result[none, {PIPELINE_ERROR_KIND}]`
        let parameters: list[string] = []
        let fields: list[string] = []
        let arguments: list[Operand] = []
        self.measure_group := signature.measure_group
        if self.measure_group != '':
            self.current_measure := '%previous.measure'
            parameters.append('i64 %previous.measure')
            fields.append('i64')
        if receiver != '':
            parameters.append('ptr %self')
            fields.append('ptr')
            let instance = Operand { kind: receiver, value: '%self' }
            arguments.append(instance)
            self.bind('self', instance)
        for index in 0..signature.parameters.len():
            let kind = signature.parameter_types.get(index)
            let name = `%p{index}`
            let ty = self.layouts.payload_type(kind)
            parameters.append(`{ty} {name}`)
            fields.append(ty)
            let argument = Operand { kind: kind, value: name }
            arguments.append(argument)
            self.bind(signature.parameters.get(index).value, argument)
        if not (try self.block(self.deferred_body(signature), scoped=false)):
            try self.generator_finished()
        let result_type = self.layouts.llvm_type(self.returns)
        let body = self.defined_function(`internal {result_type} {label}.generator({', '.join(parameters)})`, self.lines)
        let shape = `\{ {', '.join(fields)} \}`
        let entry = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                   self.element_types, self.native_declarations, self.global_slots)
        for line in entry.generator_entry(label, shape, fields, result_type):
            body.append(line)
        let factory = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        factory.substitutions := self.substitutions
        try factory.factory_preconditions(signature, receiver)
        if self.measure_group != '':
            arguments.insert(0, Operand { kind: 'int64', value: factory.current_measure })
        for line in factory.generator_factory(label, shape, parameters, arguments, self.generator_kind):
            body.append(line)
        return Ok(body)

    fn generator_entry(self, label: string, shape: string, fields: list[string], result: string, local_closure: bool = false) -> list[string]:
        let arguments: list[string] = []
        for index in 0..fields.len():
            let ty = fields.get(index)
            let address = self.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 {index}`)
            let value = self.output(`load {ty}, ptr {address}`)
            if local_closure and index == 0:
                let environment = self.output(`extractvalue {CALLABLE_VALUE} {value}, 1`)
                arguments.append(`ptr {environment}`)
                arguments.append('ptr null')
                arguments.append('ptr null')
            else:
                arguments.append(`{ty} {value}`)
        let outcome = self.output(`call {result} {label}.generator({', '.join(arguments)})`)
        let status = self.output(`extractvalue {result} {outcome}, 0`)
        let failed = self.output(`icmp eq i8 {status}, 0`)
        self.lines.append(`    br i1 {failed}, label %generator_error, label %generator_done`)
        self.lines.append('generator_error:')
        let error_type = self.layouts.llvm_type(PIPELINE_ERROR_KIND)
        let error = self.output(`extractvalue {result} {outcome}, 2`)
        let storage = self.entry_slot(error_type)
        self.lines.append(`    store {error_type} {error}, ptr {storage}`)
        self.native_declarations.set('sigil_generator_fail', 'declare void @sigil_generator_fail(ptr)')
        self.lines.append(`    call void @sigil_generator_fail(ptr {storage})`)
        self.lines.append('    br label %generator_done')
        self.lines.append('generator_done:')
        self.lines.append('    ret void')
        return self.defined_function(`internal void {label}.generator.entry(ptr %frame)`, self.lines)

    fn generator_factory(self, label: string, shape: string, parameters: list[string], arguments: list[Operand],
                         element: string) -> list[string]:
        let frame = self.capture_environment(`{label.slice(1, label.len())}.generator`, shape, arguments)
        self.element_types.add(element)
        self.native_declarations.set('sigil_generator_new', 'declare ptr @sigil_generator_new(ptr, ptr, ptr, ptr)')
        self.native_declarations.set('sigil_closure_release', 'declare void @sigil_closure_release(ptr)')
        let cursor = self.output(`call ptr @sigil_generator_new(ptr {label}.generator.entry, ptr @sigil_closure_release, ptr {frame}, ptr @{element_operations(element)})`)
        self.lines.append(`    ret ptr {cursor}`)
        return self.defined_function(`ptr {label}({', '.join(parameters)})`, self.lines)

    fn generator_finished(self) -> Result[None, CodegenError]:
        let result = self.pack_result(self.returns, '0', success=true)
        return self.emit_return_value(Operand { kind: self.returns, value: result, owned: true })

    fn emit_yield(self, node: Node) -> Result[None, CodegenError]:
        let child = node.children.get(0)
        return self.yield_value(try self.expression(child), child)

    fn yield_value(self, operand: Operand, node: Node) -> Result[None, CodegenError]:
        let value = try self.convert(operand, self.generator_kind, node)
        let slot = self.entry_slot(self.layouts.element_storage_type(self.generator_kind))
        self.store_element(slot, self.generator_kind, self.retain(value))
        self.native_declarations.set('sigil_generator_yield', 'declare i8 @sigil_generator_yield(ptr)')
        let status = self.output(`call i8 @sigil_generator_yield(ptr {slot})`)
        let released = self.output(`icmp ne i8 {status}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {released}, label %generator_released{label}, label %generator_resumed{label}`)
        self.lines.append(`generator_released{label}:`)
        try self.generator_finished()
        self.lines.append(`generator_resumed{label}:`)
        return Ok(None)

    fn emit_yield_from(self, node: Node) -> Result[bool, CodegenError]:
        return self.iterator_for(node, node.children.get(0), self.generator_kind, delegate=true)

    fn define_local_generator(self, declared: LocalCallable, kind: string, parameters: list[string],
                              captures: LocalCaptures, siblings: list[LocalVariant]) -> Result[None, CodegenError]:
        let signature = declared.signature
        let label = declared.label
        let factory = self.local_callable_emitter(declared, kind, captures, siblings)
        if factory.has_precondition(signature):
            factory.contract_caller := factory.take_contract_caller()
            let _ = factory.local_parameters(signature, signature.parameters.len(), with_context=true)
            for clause in leading_contracts(signature.body):
                try factory.precondition(clause)
            factory.release_temporaries(0)
        # The cursor may escape the declaring function. Retain the closure
        # in its frame so that cancellation also releases captured values.
        let closure = factory.packed_callable(kind, label, '%environment')
        let values = [Operand { ...closure, owned: false }]
        let fields = [CALLABLE_VALUE]
        for index in 0..signature.parameter_types.len():
            let parameter = signature.parameter_types.get(index)
            fields.append(self.layouts.payload_type(parameter))
            values.append(Operand { kind: parameter, value: `%arg{index}` })
        let shape = `\{ {', '.join(fields)} \}`
        let entry = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                   self.element_types, self.native_declarations, self.global_slots)
        let result = self.layouts.llvm_type(`Result[none, {PIPELINE_ERROR_KIND}]`)
        let sections = entry.generator_entry(label, shape, fields, result, local_closure=true)
        for line in factory.generator_factory(label, shape, parameters, values, signature.generator_element):
            sections.append(line)
        self.native_declarations.set(label.slice(1, label.len()), '\n'.join(sections))
        return Ok(None)
