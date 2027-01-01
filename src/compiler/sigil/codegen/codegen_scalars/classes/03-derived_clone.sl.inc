    fn copy_value(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        let borrowed = Operand { ...operand, owned: false }
        let copy = try self.derived_clone(borrowed, node)
        self.release(operand)
        return Ok(copy)

    fn derived_clone(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        let kind = operand.kind
        let instance = self.layouts.object_layout(kind)
        if instance is LoweredClass:
            if kind.starts_with(`{WEAK_TYPE}[`):
                return Ok(Operand { kind: kind, value: self.retain(operand), owned: true })
            if instance.method('clone') is not ClassMethod:
                return Err(unsupported(node))
            let callee = self.object_dispatch(operand.value, instance.method_slot('clone'), 'clone')
            return Ok(self.object_invoke(callee, kind, [], operand.value))
        let interface_layout = self.layouts.protocol_layout(kind)
        if interface_layout is LoweredProtocol:
            let index = interface_layout.slot('clone')
            if index < 0:
                return Err(unsupported(node))
            let data = self.protocol_part(operand, 0)
            let callee = self.protocol_slot(self.protocol_part(operand, 1), index)
            let copied = self.output(`call {PROTOCOL_VALUE} {callee}(ptr {data})`)
            return Ok(Operand { kind: kind, value: copied, owned: true })
        let family = self.layouts.reference_family(kind)
        if family == 'matrix':
            self.native_declarations.set('sigil_matrix_copy', 'declare ptr @sigil_matrix_copy(ptr)')
            let copied = self.output(`call ptr @sigil_matrix_copy(ptr {operand.value})`)
            return Ok(Operand { kind: kind, value: copied, owned: true })
        if family in ['list', 'array', 'set', 'map']:
            let elements = match family:
                'list' => [list_element(kind)]
                'array' => [array_parts(kind).get(0)]
                'set' => [set_element(kind)]
                _ => map_parts(kind)
            let callback_types = ['ptr']
            let arguments = [`ptr {operand.value}`]
            for element in elements:
                callback_types.append('ptr')
                let callback = try self.clone_callback(element, node)
                arguments.append(`ptr {callback}`)
            let callee = `sigil_{family}_clone`
            self.native_declarations.set(callee, `declare ptr @{callee}({', '.join(callback_types)})`)
            return Ok(Operand { kind: kind, value: self.output(`call ptr @{callee}({', '.join(arguments)})`), owned: true })
        let parts = tagged_parts(kind)
        if parts.len() != 0:
            return self.clone_tagged(operand, parts, node)
        # Tuples, records, and enums already own frozen copies of their fields.
        if scalar(kind) or kind in ['none', 'complex'] or fixed_tuple_kind(kind) or self.layouts.record_layout(kind) is LoweredRecord or family in ['range', 'enum']:
            return Ok(Operand { kind: kind, value: self.retain(operand), owned: self.needs_storage(kind) })
        return Err(unsupported(node))

    fn clone_tagged(self, operand: Operand, parts: list[string], node: Node) -> Result[Operand, CodegenError]:
        let ty = self.layouts.llvm_type(operand.kind)
        let tagged_union = operand.kind.starts_with('Union[')
        let tag_type = tagged_union ? 'i32' : parts.len() == 1 ? 'i1' : 'i8'
        let tag = self.output(`extractvalue {ty} {operand.value}, 0`)
        let destination = self.entry_slot(ty)
        let tagged = self.output(`insertvalue {ty} zeroinitializer, {tag_type} {tag}, 0`)
        self.lines.append(`    store {ty} {tagged}, ptr {destination}`)
        let end = self.next_label()
        for index in 0..parts.len():
            let field = parts.get(index)
            if field == 'none':
                continue
            let label = self.next_label()
            let tag_value = tagged_union ? index : index == 0 ? 1 : 0
            let active = self.output(`icmp eq {tag_type} {tag}, {tag_value}`)
            self.lines.append(`    br i1 {active}, label %clone_member{label}, label %clone_skip{label}`)
            self.lines.append(`clone_member{label}:`)
            let member = self.output(`extractvalue {ty} {operand.value}, {index + 1}`)
            let copy = try self.derived_clone(Operand { kind: field, value: member }, node)
            let written = self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(field)} {copy.value}, {index + 1}`)
            self.lines.append(`    store {ty} {written}, ptr {destination}`)
            self.lines.append(`    br label %clone_end{end}`)
            self.lines.append(`clone_skip{label}:`)
        self.lines.append(`    br label %clone_end{end}`)
        self.lines.append(`clone_end{end}:`)
        let copied = self.output(`load {ty}, ptr {destination}`)
        return Ok(Operand { kind: operand.kind, value: copied, owned: self.needs_storage(operand.kind) })

    fn clone_callback(self, kind: string, node: Node) -> Result[string, CodegenError]:
        if scalar(kind) or kind == 'complex' or fixed_tuple_kind(kind) or self.layouts.record_layout(kind) is LoweredRecord or self.layouts.reference_family(kind) == 'enum':
            return Ok('null')
        let name = `.sigil.clone.{encoding.hex(encoding.utf8(kind))}`
        if self.native_declarations.get(name) is None:
            self.native_declarations.set(name, '')
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let value = emitter.load_element('%source', kind)
            let copy = try emitter.derived_clone(Operand { kind: kind, value: value }, node)
            emitter.store_element('%target', kind, copy.value)
            emitter.lines.append('    ret void')
            let definition = emitter.defined_function(`internal void @{name}(ptr %target, ptr %source)`, emitter.lines)
            self.native_declarations.set(name, '\n'.join(definition))
        return Ok(`@{name}`)
