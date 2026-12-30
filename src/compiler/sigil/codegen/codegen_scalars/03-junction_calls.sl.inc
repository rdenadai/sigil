    fn distribute_direct(self, node: Node, kind: string, signature: Signature, callee: string,
                         values: list[Operand], distributed: set[int64]) -> Result[Operand, CodegenError]:
        let inputs: list[Operand] = []
        let routed: set[int64] = {}
        for index in self.method_input_order(node, signature, signature):
            if index < 0 or index >= values.len():
                return Err(unsupported(node))
            if distributed.contains(index):
                routed.add(inputs.len())
            inputs.append(values.get(index))
        return self.distribute_call(node, kind, signature, callee, inputs, routed)

    fn distribute_method(self, member: Node, result_kind: string, signature: Signature, held: Operand,
                         values: list[Operand], distributed: set[int64], start: int64, direct: string = '') -> Result[Operand, CodegenError]:
        # The receiver is evaluated once and retained alongside the scalar arguments.
        let inputs: list[Operand] = [held]
        let routed: set[int64] = {}
        let group_modes = junction_kind(held.kind)
        if group_modes:
            routed.add(0)
            for kind in junction_parts(held.kind):
                if junction_kind(kind):
                    group_modes := false
        for index in self.method_input_order(member, signature, signature):
            if index < 0 or index >= values.len():
                return Err(unsupported(member))
            let argument = values.get(index)
            if distributed.contains(index):
                routed.add(inputs.len())
                if group_modes and self.junction_mode(held.kind) != self.junction_mode(argument.kind):
                    let mode = self.junction_mode(held.kind) == 1 ? 'all' : 'any'
                    argument := self.hold_argument(self.build_junction(`{mode}[{argument.kind}]`, [argument], share=true))
            inputs.append(argument)
        let callee = direct == '' ? '' : `super:{direct}`
        let output = try self.distribute_call(member, result_kind, signature, callee, inputs, routed)
        self.release_temporaries(start)
        return Ok(output)

    # Distribute source arguments in lexical order. Each concrete method can
    # declare the named parameters in a different order.
    fn method_input_order(self, member: Node, first: Signature, target: Signature) -> list[int64]:
        let order: list[int64] = []
        let supplied: set[int64] = {}
        for index in 0..member.children.len():
            let part = member.children.get(index)
            if member.kind == 'IndexedCall' and index == member.children.len() - 1:
                continue
            if part.kind == 'SpreadExpression':
                let identity: list[int64] = []
                for index in 0..first.parameters.len():
                    identity.append(index)
                return identity
            if part.kind in ['SourceEnd', 'TypeArguments']:
                continue
            if part.kind == 'NamedArgument':
                supplied.add(first.parameter_index(part.value))
                order.append(target.parameter_index(part.value))
            else:
                supplied.add(order.len())
                order.append(order.len())
        for index in 0..first.parameters.len():
            if not supplied.contains(index):
                order.append(target.parameter_index(first.parameters.get(index).value))
        return order

    fn junction_parameter(self, kind: string) -> bool:
        let payload = kind
        loop option_part(payload) != '':
            payload := option_part(payload)
        return junction_kind(payload)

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
                        if junction_kind(kind) and not self.junction_parameter(wanted) and wanted != 'bool':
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
                if junction_kind(given) and not self.junction_parameter(wanted) and wanted != 'bool':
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
                let order: list[int64] = []
                let offset: int64 = 0
                if callee.starts_with('super:'):
                    target := callee.slice(6, callee.len())
                    receiver := values.get(0).value
                    order := self.method_input_order(node, signature, signature)
                    offset := 1
                else if callee == '':
                    let instance = values.get(0)
                    let layout = self.layouts.object_layout(instance.kind)
                    let interface_layout = self.layouts.protocol_layout(instance.kind)
                    if layout is LoweredClass:
                        let concrete = layout.method(node.value)
                        if concrete is ClassMethod:
                            order := self.method_input_order(node, signature, concrete.signature)
                        receiver := instance.value
                        target := emitter.object_dispatch(receiver, layout.method_slot(node.value), node.value)
                    else if interface_layout is LoweredProtocol and interface_layout.slot(node.value) >= 0:
                        order := self.method_input_order(node, signature, signature)
                        receiver := emitter.protocol_part(instance, 0)
                        let table = emitter.protocol_part(instance, 1)
                        target := emitter.protocol_slot(table, interface_layout.slot(node.value))
                    else:
                        return Err(unsupported(node))
                    offset := 1
                else:
                    order := self.method_input_order(node, signature, signature)
                if signature.parameter_types.len() + offset != values.len():
                    return Err(unsupported(node))
                if order.len() != 0:
                    let inputs = values.clone()
                    for index in 0..order.len():
                        let slot = order.get(index)
                        if slot < 0 or slot + offset >= values.len():
                            return Err(unsupported(node))
                        values.set(slot + offset, inputs.get(index + offset))
                for index in offset..values.len():
                    let value = try emitter.convert(values.get(index), signature.parameter_types.get(index - offset), node)
                    placed.append(value)
                if signature.native_intrinsic.starts_with('llvm.'):
                    result := try emitter.native_call(signature, placed, node)
                else:
                    result := emitter.object_invoke(target, signature.return_type, placed, receiver)
                if result.kind == 'none':
                    result := Operand { kind: 'none', value: '0' }
                for value in placed:
                    emitter.release(value)
            else if callee == '@text':
                let source = values.get(0)
                result := try emitter.lower_text_member(Operand { ...source, kind: refinement_storage(source.kind) },
                                                         node, node.token, projected=kind, prepared=values)
            else if callee == '@hashed':
                result := try emitter.hashed_operation(values.get(0), node, node.token, values, kind)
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
                let label = `{symbol(routine.module_name, routine.name)}.junction.default.{slot}`
                let kind = routine.parameter_types.get(slot)
                let definition = DefaultExpression(label, routine.module_name, initializer, kind)
                values.append(self.hold_argument(try self.junction_default(definition, routine, parameter)))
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

    # An independent default runs once before distribution. It has no
    # receiver or preceding argument slots, but it still inherits the
    # caller's active handlers and must observe an abort before the call.
    fn junction_default(self, definition: DefaultExpression, routine: Signature, parameter: Node) -> Result[Operand, CodegenError]:
        let effects = routine.default_effects.get(parameter.value)
        definition.effectful := effects is set[string] and suspending_default(effects)
        if default_uses_try(definition.expression) or definition.effectful and self.effect_signal == 'null':
            return Err(unsupported(definition.expression))
        self.layouts.register_default(definition)
        let result = self.object_invoke(definition.label, definition.kind, [], effectful=definition.effectful)
        if definition.effectful:
            try self.check_effect_abort()
        return Ok(result)
