    fn junction_parameters(self, node: Node, signature: Signature) -> set[int64]:
        let distributed: set[int64] = {}
        let position: int64 = 0
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            if (argument.kind in ['SourceEnd', 'TypeArguments', 'SpreadExpression'] or
                (node.kind == 'IndexedCall' and index == node.children.len() - 1)):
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

    fn distribute_call(self, node: Node, kind: string, signature: Signature, callee: string, values: list[Operand],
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

    fn junction_call_callback(self, node: Node, kind: string, signature: Signature, callee: string, types: list[string],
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
            else:
                let placed: list[Operand] = []
                for index in 0..values.len():
                    let value = try emitter.convert(values.get(index), signature.parameter_types.get(index), node)
                    placed.append(value)
                result := emitter.object_invoke(callee, signature.return_type, placed)
                if result.kind == 'none':
                    result := Operand { kind: 'none', value: '0' }
                for value in placed:
                    emitter.release(value)
            emitter.store_element('%result', kind, emitter.retain(result))
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %arguments, ptr %result)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)
