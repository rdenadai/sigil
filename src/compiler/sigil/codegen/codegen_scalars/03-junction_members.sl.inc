    fn homogeneous_receiver(self, kind: string) -> bool:
        let parts = junction_parts(kind)
        if parts.len() == 0:
            return false
        for part in parts:
            if part != parts.get(0):
                return false
        return true

    fn simple_junction_selector(self, member: Node) -> bool:
        if member.kind == 'ClassMemberAccess':
            return member.children.len() == 0 or self.simple_junction_selector(member.children.get(0))
        if member.kind != 'CallExpression':
            return false
        for argument in member.children:
            if argument.kind == 'TypeArguments':
                continue
            if argument.kind == 'ClassMemberAccess':
                let info = self.kinds.get(key(argument.kind, argument.token, argument.value))
                if info is Annotation and info.variant != '' and self.layouts.enum_layout(info.inferred) is EnumLayout:
                    continue
            if argument.kind == 'CastExpression' and argument.children.len() == 1 and argument.children.get(0).kind == 'IntegerLiteral':
                continue
            if argument.kind not in ['IntegerLiteral', 'FloatLiteral', 'StringLiteral', 'CharLiteral', 'ByteLiteral', 'BooleanLiteral', 'NoneLiteral']:
                return false
        return true

    fn distribute_unary(self, node: Node, value: Operand, kind: string) -> Result[Operand, CodegenError]:
        let inputs = junction_parts(value.kind)
        let outputs = junction_parts(kind)
        if inputs.len() != outputs.len():
            return Err(unsupported(node))
        let case_type = '{ ptr, ptr, ptr, ptr, ptr }'
        let array_type = `[{inputs.len()} x {case_type}]`
        let cases = inputs.len() == 0 ? 'null' : self.entry_slot(array_type)
        for index in 0..inputs.len():
            let input = inputs.get(index)
            let result = outputs.get(index)
            let apply = try self.junction_unary_callback(node, input, result)
            self.element_types.add(result)
            let fields = [self.junction_tag(input), `@{element_operations(result)}`, self.junction_tag(result),
                          self.junction_printer(result), apply]
            let item = self.output(`getelementptr inbounds {array_type}, ptr {cases}, i32 0, i64 {index}`)
            for field in 0..fields.len():
                let slot = self.output(`getelementptr inbounds {case_type}, ptr {item}, i32 0, i32 {field}`)
                self.lines.append(`    store ptr {fields.get(field)}, ptr {slot}`)
        self.native_declarations.set('sigil_junction_map_unary', 'declare ptr @sigil_junction_map_unary(ptr, i8, ptr, i64)')
        let result = self.output(`call ptr @sigil_junction_map_unary(ptr {value.value}, i8 {self.junction_mode(kind)}, ptr {cases}, i64 {inputs.len()})`)
        self.release(value)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn junction_unary_callback(self, node: Node, source: string, kind: string) -> Result[string, CodegenError]:
        let context = encoding.hex(encoding.utf8(','.join([node.kind, node.token.kind, node.value, source, kind])))
        let projection = node.kind == 'ClassMemberAccess' and self.layouts.protocol_layout(source) is LoweredProtocol
        let operation = projection ? 'protocol.field' : 'unary'
        let name = `.sigil.junction.{operation}{self.source_label}.{node.token.line}.{node.token.column}.{context}`
        if self.native_declarations.get(name) is None:
            let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                         self.element_types, self.native_declarations, self.global_slots)
            let input = Operand { kind: source, value: emitter.load_element('%operand', source) }
            let storage = refinement_storage(source)
            let result = (junction_kind(source) ? try emitter.distribute_unary(node, input, kind) :
                node.kind == 'PrimitiveParse' ? try emitter.parse_primitive(input, node.value, kind, node) :
                node.kind == 'RefinementCast' ? try emitter.check_refined_operand(node, kind,
                    try emitter.convert(input, refinement_storage(kind), node)) :
                node.kind == 'UnaryExpression' ? try emitter.junction_unary_member(node, kind, input) :
                node.kind == 'CallExpression' and storage in ['string', 'char'] ?
                    try emitter.lower_text_member(Operand { ...input, kind: storage }, node, node.token, projected=kind) :
                try emitter.member_access(input, node, node.token))
            let stored = kind == 'none' ? '0' : emitter.retain(result)
            emitter.store_element('%result', kind, stored)
            emitter.lines.append('    ret void')
            let header = `internal void @{name}(ptr %operand, ptr %result)`
            self.native_declarations.set(name, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(`@{name}`)

    fn junction_unary_member(self, node: Node, kind: string, input: Operand) -> Result[Operand, CodegenError]:
        let operation = node.token.kind
        let ty = self.layouts.llvm_type(kind)
        let value = input.value
        if operation in ['++', '--']:
            let add = operation == '++'
            let binary = add ? '+' : '-'
            if kind == 'byte':
                let changed = self.checked(add ? 'uadd' : 'usub', kind, value, '1', node.token)
                return Ok(Operand { kind: kind, value: changed })
            if signed(kind):
                return self.integer_binary(node, kind, binary, value, '1')
            if floating(kind):
                return self.float_binary(node, kind, binary, value, '1.000000e+00')
            if kind == 'complex':
                return self.complex_binary(node, binary, value, self.pack_complex('1.0', '0.0'))
        if operation == 'NOT' and kind == 'bool':
            return Ok(Operand { kind: kind, value: self.output(`xor i1 {value}, true`) })
        if operation == '~' and signed(kind):
            return Ok(Operand { kind: kind, value: self.output(`xor {ty} {value}, -1`) })
        if operation == '-' and kind == 'complex':
            let (real, imag) = self.complex_parts(value)
            let a = self.output(`fsub double 0.0, {real}`)
            let b = self.output(`fsub double 0.0, {imag}`)
            return Ok(Operand { kind: kind, value: self.pack_complex(a, b) })
        if operation == '-' and floating(kind):
            return Ok(Operand { kind: kind, value: self.output(`fneg {ty} {value}`) })
        if operation == '-' and (self.layouts.object_layout(kind) is LoweredClass or self.layouts.record_layout(kind) is LoweredRecord):
            return self.lower_core_arithmetic(input, 'negate', [], node)
        if operation == '-' and signed(kind):
            return Ok(Operand { kind: kind, value: self.checked('ssub', kind, '0', value, node.token) })
        return Err(unsupported(node))
