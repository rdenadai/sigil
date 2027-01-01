    fn install_captures(self, emitter: ScalarFunction, names: list[string], slots: list[StorageSlot], shape: string) -> None:
        for index in 0..names.len():
            let captured = slots.get(index)
            let address = emitter.output(`getelementptr inbounds {shape}, ptr %environment, i32 0, i32 {index}`)
            self.install_capture(emitter, names.get(index), captured, address)

    fn install_capture(self, emitter: ScalarFunction, name: string, captured: StorageSlot, address: string) -> None:
        emitter.values.set(name, StorageSlot { kind: captured.kind, address: address })
        # An omitted argument calls the default attached to the captured declaration.
        let declared = self.local_callables.get(captured.address)
        if declared is LocalCallable:
            emitter.local_callables.set(address, declared)

    fn bind_local_callable(self, name: string, value: Operand, declaration: LocalCallable) -> None:
        self.bind(name, value)
        let slot = self.values.get(name)
        if slot is StorageSlot:
            self.local_callables.set(slot.address, declaration)

    fn declare_local_callable(self, node: Node, lambda_node: Option[Node] = None) -> Result[None, CodegenError]:
        let declaration = self.kinds.get(key(node.kind, node.token, node.value))
        if declaration is not Annotation:
            return Err(unsupported(node))
        let generic = declaration.reference_module == '@local-generic-function'
        let parameters: list[Node] = []
        let body = node.children
        if lambda_node is Node:
            # A lambda with defaults uses the same capture environment and
            # per-argument thunks as a named local function.
            parameters := lambda_node.children.get(0).children
            let value = lambda_node.children.get(2).children.get(0)
            body := [Node('ReturnStatement', '', value.token, [value])]
        else if node.children.len() > 0 and node.children.get(0).kind == 'Parameters':
            let header = node.children.get(0)
            if not generic and node.children.get(3).children.len() != 0:
                return Err(unsupported(node))
            parameters := header.children
            body := node.children.get(2).children
        let captures = try self.local_captures(node, parameters, body, declaration.binding_index)
        if generic:
            return self.declare_generic_local(node, declaration, parameters, body, captures)
        let kind = self.resolve_kind(declaration.inferred)
        let routine = try self.local_routine(node, kind, parameters, body, captures.shape, self.substitutions)
        if self.native_declarations.get(routine.label.slice(1, routine.label.len())) is None:
            try self.define_local_callable(routine, kind, captures)
        let name = routine.label.slice(1, routine.label.len())
        let environment = self.capture_environment(name, captures.shape, captures.values)
        self.closure_captures.set(routine.label, captures)
        if has_callable_user_effects(kind):
            self.register_closure_value(kind, routine.label, routine.signature, captures.names, captures.slots,
                                        captures.shape)
        self.bind_local_callable(node.value, self.packed_callable(kind, routine.label, environment), routine)
        self.track_local_suspension(node, kind, parameters, body, captures)
        return Ok(None)

    # The concrete environment already records the capture order used by
    # the closure ABI. Reuse it when splitting the callable instead of
    # re-reading names from the enclosing scope at the later handle site.
    fn track_local_suspension(self, node: Node, kind: string, parameters: list[Node],
                              body: list[Node], captures: LocalCaptures) -> None:
        if (not has_callable_user_effects(kind) or self.substitutions.len() != 0 or body.len() != 1 or
            body.get(0).kind != 'ReturnStatement' or body.get(0).children.len() != 1 or self.references_loop_index(body, node.value)):
            return
        let slot = self.values.get(node.value)
        let source = self.source_body
        if (slot is not StorageSlot or source is not list[Node] or self.effect_factory_binding_written(source, node.value)):
            return
        let request = self.lambda_stage_request(body)
        if request is not Node:
            return
        for index in 0..(request.children.len() - 1):
            if not self.suspension_input_call(request.children.get(index)):
                return
        let parts = callable_parts(kind)
        if parts.len() != parameters.len() + 1:
            return
        let returned = parts.get(parameters.len())
        if not self.suspension_type(returned) or self.node_kind(body.get(0).children.get(0)) != returned:
            return
        let arguments: list[Node] = [...parameters]
        let types: list[string] = []
        for index in 0..parameters.len():
            if not self.suspension_type(parts.get(index)):
                return
            types.append(parts.get(index))
        for index in 0..captures.names.len():
            let captured = captures.slots.get(index)
            if not self.suspension_type(captured.kind):
                return
            arguments.append(Node('Identifier', captures.names.get(index), node.token, []))
            types.append(captured.kind)
        let signature = Signature('', node.token, arguments, types, returned, body, GenericParameters())
        self.effect_lambdas.set(slot.address, signature)

    fn immutable_effect_alias(self, binding: Node, node: Node, kind: string) -> Option[Signature]:
        let source = self.source_body
        if (source is not list[Node] or self.effect_factory_binding_written(source, binding.value) or
            self.effect_factory_binding_written(source, node.value)):
            return None
        let slot = self.values.get(node.value)
        if slot is not StorageSlot or slot.kind != kind or self.effect_factory_bindings.contains(slot.address):
            return None
        return self.effect_lambdas.get(slot.address)

    fn local_captures(self, node: Node, parameters: list[Node], body: list[Node], binding: int64) -> Result[LocalCaptures, CodegenError]:
        let excluded: set[string] = {node.value}
        let captures: set[string] = {}
        # A named local belongs to the caller's recursion, but a lambda
        # can run independently after that call has returned.
        if node.kind == 'FunctionDeclaration' and self.current_measure != '':
            let key = '.contract.measure'
            if not self.values.contains(key):
                self.bind(key, Operand { kind: 'int64', value: self.current_measure })
            captures.add(key)
        for parameter in parameters:
            if parameter.children.len() > 1:
                self.collect_lambda_captures(parameter.children.get(1), excluded, captures, binding)
            excluded.add(parameter.value)
        for statement in body:
            self.collect_lambda_captures(statement, excluded, captures, binding)
        let names: list[string] = []
        for name in captures:
            names.append(name)
        names.sort()
        let types: list[string] = []
        let slots: list[StorageSlot] = []
        let values: list[Operand] = []
        for name in names:
            let captured = self.values.get(name)
            if captured is not StorageSlot:
                return Err(unsupported(node))
            slots.append(captured)
            values.append(self.load_slot(captured, captured.kind))
            types.append(self.layouts.payload_type(captured.kind))
        let shape = `\{ {', '.join(types)} \}`
        return Ok(LocalCaptures { names: names, slots: slots, values: values, shape: shape })

    fn local_routine(self, node: Node, kind: string, parameters: list[Node], body: list[Node], shape: string,
                     substitutions: map[string, string]) -> Result[LocalCallable, CodegenError]:
        let parts = callable_parts(kind)
        if parts.len() != parameters.len() + 1:
            return Err(unsupported(node))
        let parameter_types: list[string] = []
        for index in 0..parameters.len():
            parameter_types.append(parts.get(index))
        let bindings = substitutions.keys()
        bindings.sort()
        let specialization: list[string] = []
        for parameter in bindings:
            specialization.append(substitutions.get(parameter, ''))
        let context = ','.join([kind, shape, ','.join(specialization)])
        let name = `.sigil.local{self.source_label}.{node.token.line}.{node.token.column}.{encoding.hex(encoding.utf8(context))}`
        let signature = Signature(node.value, node.token, parameters, parameter_types, parts.get(parts.len() - 1), body, GenericParameters())
        signature.asynchronous := (node.children.len() > 0 and node.children.get(0).kind == 'Parameters' and
                                   node.children.get(0).value.starts_with('async+'))
        if first_yield(body) is Node:
            signature.generator_element := iterator_element(signature.return_type)
        return Ok(LocalCallable(signature, `@{name}`))

    fn local_callable_emitter(self, declared: LocalCallable, kind: string, captures: LocalCaptures,
                              siblings: list[LocalVariant]) -> ScalarFunction:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.substitutions := self.substitutions
        self.install_captures(emitter, captures.names, captures.slots, captures.shape)
        let measure = emitter.values.get('.contract.measure')
        if measure is StorageSlot:
            emitter.current_measure := emitter.load_slot(measure, 'int64').value
            emitter.measure_group := self.measure_group
        if siblings.len() == 0:
            emitter.bind_recursive_callable(declared.signature.name, kind, declared)
        else:
            for variant in siblings:
                emitter.bind_recursive_callable(variant.binding, variant.kind, variant.routine)
        return emitter

    fn bind_recursive_callable(self, name: string, kind: string, routine: LocalCallable) -> None:
        # The caller keeps the environment alive throughout the body.
        let recursive = self.packed_callable(kind, routine.label, '%environment')
        let slot = self.entry_slot(CALLABLE_VALUE)
        self.lines.append(`    store {CALLABLE_VALUE} {recursive.value}, ptr {slot}`)
        self.values.set(name, StorageSlot { kind: kind, address: slot })
        self.local_callables.set(slot, routine)

    fn local_parameters(self, signature: Signature, count: int64, with_context: bool = false) -> list[string]:
        let arguments = ['ptr %environment']
        if with_context:
            arguments.append('ptr %handlers')
            arguments.append('ptr %signal')
        for index in 0..count:
            let kind = signature.parameter_types.get(index)
            let value = `%arg{index}`
            arguments.append(`{self.layouts.payload_type(kind)} {value}`)
            self.bind(signature.parameters.get(index).value, Operand { kind: kind, value: value })
        return arguments

    fn define_local_callable(self, declared: LocalCallable, kind: string, captures: LocalCaptures,
                             siblings: list[LocalVariant] = []) -> Result[None, CodegenError]:
        let signature = declared.signature
        let emitter = self.local_callable_emitter(declared, kind, captures, siblings)
        emitter.in_task_body := signature.asynchronous
        emitter.returns := signature.asynchronous ? task_result(signature.return_type) : signature.return_type
        if has_callable_user_effects(kind):
            emitter.effect_handlers := '%handlers'
            emitter.effect_signal := '%signal'
            emitter.effect_returns := true
        let arguments = emitter.local_parameters(signature, signature.parameters.len(), with_context=true)
        let generator = signature.generator_element != ''
        if generator:
            emitter.generator_kind := signature.generator_element
            emitter.returns := `Result[none, {PIPELINE_ERROR_KIND}]`
        else if emitter.has_precondition(signature):
            emitter.contract_caller := emitter.take_contract_caller()
        emitter.prepare_postconditions(signature)
        if emitter.postconditions.len() != 0:
            for name in captures.names:
                emitter.save_postcondition_input(name)
        let statements = generator ? emitter.deferred_body(signature) : signature.body
        if not (try emitter.block(statements, scoped=false)):
            if generator:
                try emitter.generator_finished()
            else if emitter.returns == 'none':
                try emitter.emit_return_value(Operand { kind: 'none', value: '0' })
            else:
                emitter.lines.append('    unreachable')
        let body = generator ? `{declared.label}.generator` : signature.asynchronous ? `{declared.label}.body` : declared.label
        let header = `internal {self.layouts.llvm_type(emitter.returns)} {body}({', '.join(arguments)})`
        self.native_declarations.set(body.slice(1, body.len()), '\n'.join(emitter.defined_function(header, emitter.lines)))
        if generator:
            try self.define_local_generator(declared, kind, arguments, captures, siblings)
        else if signature.asynchronous:
            self.define_local_task(declared, kind, arguments, body)
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            if parameter.children.len() < 2:
                continue
            let initializer = parameter.children.get(1)
            let default_emitter = self.local_callable_emitter(declared, kind, captures, siblings)
            # Like the local function, its default thunks use the closure ABI.
            default_emitter.effect_handlers := '%handlers'
            default_emitter.effect_signal := '%signal'
            default_emitter.effect_returns := true
            let inputs = default_emitter.local_parameters(signature, index, with_context=true)
            let expected = signature.parameter_types.get(index)
            let returned = try self.local_default_result(signature, initializer, expected)
            default_emitter.returns := returned
            let value = try default_emitter.convert(try default_emitter.expression(initializer), expected, initializer)
            if returned == expected:
                try default_emitter.emit_return_value(value)
            else:
                let result = default_emitter.pack_result(returned, default_emitter.retain(value), true)
                try default_emitter.emit_return_value(Operand { kind: returned, value: result, owned: true })
            let name = `{declared.label}.default.{index}`
            let header = `internal {self.layouts.llvm_type(returned)} {name}({', '.join(inputs)})`
            self.native_declarations.set(name, '\n'.join(default_emitter.defined_function(header, default_emitter.lines)))
        return Ok(None)

    fn local_default_result(self, signature: Signature, initializer: Node, expected: string) -> Result[string, CodegenError]:
        if not default_uses_try(initializer):
            return Ok(expected)
        let parts = sum_parts(signature.return_type)
        if parts.len() != 2:
            return Err(unsupported(initializer))
        return Ok(`Result[{expected}, {parts.get(1)}]`)

    fn call_local_default(self, signature: Signature, callee: string, environment: string, values: list[Operand],
                          index: int64, node: Node) -> Result[Operand, CodegenError]:
        self.mark_unframed(user_effects(signature))
        let arguments = [`ptr {environment}`, `ptr {self.effect_handlers}`, `ptr {self.effect_signal}`]
        for earlier in 0..index:
            let value = values.get(earlier)
            arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        let expected = signature.parameter_types.get(index)
        let initializer = signature.parameters.get(index).children.get(1)
        let returned = try self.local_default_result(signature, initializer, expected)
        let value = self.output(`call {self.layouts.llvm_type(returned)} {callee}.default.{index}({', '.join(arguments)})`)
        let result = Operand { kind: returned, value: value, owned: self.needs_storage(returned) }
        if self.effect_signal != 'null':
            try self.check_effect_abort()
        return returned == expected ? Ok(result) : self.propagate_result(result, node)
