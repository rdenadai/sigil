    fn distribute_method(self, member: Node, result_kind: string, signature: Signature, held: Operand,
                         values: list[Operand], distributed: set[int64], start: int64) -> Result[Operand, CodegenError]:
        # The receiver is evaluated once and retained alongside the scalar arguments.
        let inputs: list[Operand] = [held]
        let routed: set[int64] = {}
        if junction_kind(held.kind):
            routed.add(0)
        for index in 0..values.len():
            if distributed.contains(index):
                routed.add(index + 1)
            inputs.append(values.get(index))
        let output = try self.distribute_call(member, result_kind, signature, '', inputs, routed)
        self.release_temporaries(start)
        return Ok(output)

    fn junction_parameters(self, node: Node, signature: Signature) -> set[int64]:
        let distributed: set[int64] = {}
        let position: int64 = 0
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            if (argument.kind in ['SourceEnd', 'TypeArguments'] or
                (node.kind == 'IndexedCall' and index == node.children.len() - 1)):
                continue
            if argument.kind == 'SpreadExpression':
                let source = argument.children.get(0)
                let kinds: list[string] = []
                if source.kind == 'TupleLiteral':
                    for item in source.children:
                        kinds.append(self.node_kind(item))
                else:
                    kinds := tuple_parts(self.node_kind(source))
                for kind in kinds:
                    if position < signature.parameter_types.len():
                        let wanted = signature.parameter_types.get(position)
                        if junction_kind(kind) and not junction_kind(wanted) and wanted != 'bool':
                            distributed.add(position)
                    position += 1
                continue
            let slot = position
            if argument.kind == 'NamedArgument':
                slot := -1
                for parameter in 0..signature.parameters.len():
                    if signature.parameters.get(parameter).value == argument.value:
                        slot := parameter
                        break
            else:
                position += 1
            if slot >= 0 and slot < signature.parameter_types.len():
                let wanted = signature.parameter_types.get(slot)
                let given = self.node_kind(collection_argument(argument))
                if junction_kind(given) and not junction_kind(wanted) and wanted != 'bool':
                    distributed.add(slot)
        return distributed

    fn junction_call_combinations(self, values: list[Operand], distributed: set[int64]) -> list[list[string]]:
        let combinations: list[list[string]] = [[]]
        for index in 0..values.len():
            let kind = values.get(index).kind
            let choices = distributed.contains(index) ? junction_parts(kind) : [kind]
            let next: list[list[string]] = []
            for prefix in combinations:
                for member in choices:
                    next.append([...prefix, member])
            combinations := next
        return combinations

    fn distribute_call(self, node: Node, kind: string, signature: Option[Signature], callee: string, values: list[Operand],
                       distributed: set[int64]) -> Result[Operand, CodegenError]:
        let members = junction_parts(kind)
        let combinations = self.junction_call_combinations(values, distributed)
        if members.len() != combinations.len() or values.len() == 0:
            return Err(unsupported(node))
        let argument_type = '{ ptr, ptr, ptr, ptr }'
        let argument_array = `[{values.len()} x {argument_type}]`
        let arguments = self.entry_slot(argument_array)
        for index in 0..values.len():
            let value = values.get(index)
            let fields = [value.value, 'null', 'null', 'null']
            if not distributed.contains(index):
                let storage = self.entry_slot(self.layouts.element_storage_type(value.kind))
                self.store_element(storage, value.kind, value.value)
                self.element_types.add(value.kind)
                fields := ['null', `@{element_operations(value.kind)}`, self.junction_tag(value.kind), storage]
            let argument = self.output(`getelementptr inbounds {argument_array}, ptr {arguments}, i32 0, i64 {index}`)
            for field in 0..fields.len():
                let field_slot = self.output(`getelementptr inbounds {argument_type}, ptr {argument}, i32 0, i32 {field}`)
                self.lines.append(`    store ptr {fields.get(field)}, ptr {field_slot}`)
        let case_type = '{ i64, ptr, ptr, ptr, ptr, ptr }'
        let case_array = `[{members.len()} x {case_type}]`
        let cases = members.len() == 0 ? 'null' : self.entry_slot(case_array)
        for index in 0..members.len():
            let member = members.get(index)
            let types = combinations.get(index)
            let tags_type = `[{types.len()} x ptr]`
            let tags = self.entry_slot(tags_type)
            for part in 0..types.len():
                let address = self.output(`getelementptr inbounds {tags_type}, ptr {tags}, i32 0, i64 {part}`)
                self.lines.append(`    store ptr {self.junction_tag(types.get(part))}, ptr {address}`)
            let callback = try self.junction_call_callback(node, member, signature, callee, types, distributed)
            self.element_types.add(member)
            let fields = [string(types.len()), tags, `@{element_operations(member)}`, self.junction_tag(member),
                          self.junction_printer(member), callback]
            let place = self.output(`getelementptr inbounds {case_array}, ptr {cases}, i32 0, i64 {index}`)
            for field in 0..fields.len():
                let field_slot = self.output(`getelementptr inbounds {case_type}, ptr {place}, i32 0, i32 {field}`)
                let ty = field == 0 ? 'i64' : 'ptr'
                self.lines.append(`    store {ty} {fields.get(field)}, ptr {field_slot}`)
        self.native_declarations.set('sigil_junction_map_call', 'declare ptr @sigil_junction_map_call(i64, ptr, i8, ptr, i64)')
        let result = self.output(`call ptr @sigil_junction_map_call(i64 {values.len()}, ptr {arguments}, i8 {self.junction_mode(kind)}, ptr {cases}, i64 {members.len()})`)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn junction_call_callback(self, node: Node, kind: string, signature: Option[Signature], callee: string, types: list[string],
                              distributed: set[int64]) -> Result[string, CodegenError]:
        let context = encoding.hex(encoding.utf8(','.join([callee, kind, ','.join(types)])))
        let name = `.sigil.junction.call{self.source_label}.{node.token.line}.{node.token.column}.{context}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let values: list[Operand] = []
            let nested: set[int64] = {}
            for index in 0..types.len():
                let input = types.get(index)
                let slot = emitter.output(`getelementptr inbounds ptr, ptr %arguments, i64 {index}`)
                let stored = emitter.output(`load ptr, ptr {slot}`)
                values.append(Operand { kind: input, value: emitter.load_element(stored, input) })
                if distributed.contains(index) and junction_kind(input):
                    nested.add(index)
            let result = Operand { kind: 'none', value: '0' }
            if nested.len() != 0:
                result := try emitter.distribute_call(node, kind, signature, callee, values, nested)
            else if signature is Signature:
                let placed: list[Operand] = []
                let target = callee
                let receiver = ''
                let offset: int64 = 0
                if callee == '':
                    let instance = values.get(0)
                    let layout = self.layouts.object_layout(instance.kind)
                    let interface_layout = self.layouts.protocol_layout(instance.kind)
                    if layout is LoweredClass:
                        receiver := instance.value
                        target := emitter.object_dispatch(receiver, layout.method_slot(node.value), node.value)
                    else if interface_layout is LoweredProtocol and interface_layout.slot(node.value) >= 0:
                        receiver := emitter.protocol_part(instance, 0)
                        let table = emitter.protocol_part(instance, 1)
                        target := emitter.protocol_slot(table, interface_layout.slot(node.value))
                    else:
                        return Err(unsupported(node))
                    offset := 1
                if signature.parameter_types.len() + offset != values.len():
                    return Err(unsupported(node))
                for index in offset..values.len():
                    let value = try emitter.convert(values.get(index), signature.parameter_types.get(index - offset), node)
                    placed.append(value)
                result := emitter.object_invoke(target, signature.return_type, placed, receiver)
                if result.kind == 'none':
                    result := Operand { kind: 'none', value: '0' }
                for value in placed:
                    emitter.release(value)
            else:
                result := try emitter.invoke_junction_callable(node, values)
            emitter.store_element('%result', kind, emitter.retain(result))
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %arguments, ptr %result)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)

    fn call_junction_value(self, node: Node, receiver: Operand, info: Annotation) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let values = [self.hold_argument(receiver)]
        let arguments: list[Node] = []
        for child in node.children:
            arguments.append(collection_argument(child))
        for argument in (try self.builtin_operands(Node(node.kind, node.value, node.token, arguments))):
            values.append(argument)
        let order = self.kinds.get(key('JunctionOrder', node.token, node.value))
        if order is Annotation:
            let slots = order.variant.split(',')
            let routine = self.signatures.get(qualified(order.reference_module, order.reference_name))
            if routine is not Signature:
                return Err(unsupported(node))
            # Only independent defaults reach this point. Evaluate each once
            # after all source arguments and before forming the product.
            for index in (values.len() - 1)..slots.len():
                let slot = int64(slots.get(index))
                let parameter = routine.parameters.get(slot)
                let initializer = parameter.children.get(1)
                if default_uses_try(initializer):
                    return Err(unsupported(initializer))
                let label = `{symbol(routine.module_name, routine.name)}.junction.default.{slot}`
                let kind = routine.parameter_types.get(slot)
                let definition = DefaultExpression(label, routine.module_name, initializer, kind)
                self.layouts.register_default(definition)
                values.append(self.hold_argument(self.object_invoke(label, kind, [])))
        let distributed: set[int64] = {}
        for index in info.variant.split(','):
            distributed.add(int64(index))
        let result = try self.distribute_call(node, self.resolve_kind(info.inferred), None, '', values, distributed)
        self.release_temporaries(start)
        return Ok(result)

    fn invoke_junction_callable(self, node: Node, values: list[Operand]) -> Result[Operand, CodegenError]:
        let closure = values.get(0)
        let parts = callable_parts(closure.kind)
        if parts.len() != values.len() or has_callable_user_effects(closure.kind):
            return Err(unsupported(node))
        let callee = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 0`)
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
        let arguments = [`ptr {environment}`, 'ptr null', 'ptr null']
        let start = self.managed_slots.len()
        # Keep the Cartesian product in source order and reorder only at the call.
        let ordered = values.clone()
        let order = self.kinds.get(key('JunctionOrder', node.token, node.value))
        if order is Annotation:
            let slots = order.variant.split(',')
            for index in 0..slots.len():
                ordered.set(int64(slots.get(index)) + 1, values.get(index + 1))
        for index in 1..ordered.len():
            let value = self.hold_argument(try self.convert(ordered.get(index), parts.get(index - 1), node))
            arguments.append(`{self.layouts.payload_type(value.kind)} {value.value}`)
        let result = parts.get(parts.len() - 1)
        let call = `call {self.layouts.llvm_type(result)} {callee}({', '.join(arguments)})`
        let value = '0'
        if result == 'none':
            self.lines.append(`    {call}`)
        else:
            value := self.output(call)
        self.release_temporaries(start)
        return Ok(Operand { kind: result, value: value, owned: self.needs_storage(result) })
