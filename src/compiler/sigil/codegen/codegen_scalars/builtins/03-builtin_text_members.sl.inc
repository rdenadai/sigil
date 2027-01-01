    fn lower_builtin_length(self, node: Node, method: bool) -> Result[Operand, CodegenError]:
        let argument = node.children.get(0)
        let receiver = try self.unary_operand(node)
        if method:
            let selector = Node('CallExpression', 'len', node.token, [])
            return self.member_access(receiver, selector, node.token)
        return self.builtin_length_of(receiver, argument)

    fn builtin_length_of(self, receiver: Operand, argument: Node) -> Result[Operand, CodegenError]:
        let family = self.layouts.reference_family(receiver.kind)
        let length = ''
        if family == 'string':
            length := self.output(`call i64 @sigil_string_scalar_length(ptr {receiver.value})`)
        else if family == 'array':
            length := array_parts(receiver.kind).get(1)
        else if family in ['list', 'set', 'map', 'tuple']:
            length := self.collection_length(receiver)
        else if fixed_tuple_kind(receiver.kind):
            length := tuple_parts(receiver.kind).len().to_string()
        else if receiver.kind.starts_with('range['):
            let bounds = self.range_operand_bounds(receiver)
            let inclusive = self.output(`zext i1 {bounds.inclusive} to i8`)
            self.native_declarations.set('sigil_range_length', 'declare i64 @sigil_range_length(i64, i64, i64, i8)')
            let count = self.output(`call i64 @sigil_range_length(i64 {bounds.start}, i64 {bounds.stop}, i64 {bounds.stride}, i8 {inclusive})`)
            return Ok(Operand { kind: 'int64', value: count })
        else if matrix_element_kind(receiver.kind) != '':
            self.native_declarations.set('sigil_matrix_rows', 'declare i64 @sigil_matrix_rows(ptr)')
            length := self.output(`call i64 @sigil_matrix_rows(ptr {receiver.value})`)
        else:
            return Err(unsupported(argument))
        self.release(receiver)
        return Ok(Operand { kind: 'int64', value: length })

    fn distribute_text(self, receiver: Operand, member: Node, kind: string) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let inputs = [self.hold_argument(receiver)]
        let distributed: set[int64] = {}
        let group = junction_kind(receiver.kind)
        if group:
            distributed.add(0)
            for part in junction_parts(receiver.kind):
                if junction_kind(part):
                    group := false
        for argument in member.children:
            let value = self.hold_argument(try self.expression(collection_argument(argument)))
            if junction_kind(value.kind):
                distributed.add(inputs.len())
                if group and self.junction_mode(receiver.kind) != self.junction_mode(value.kind):
                    let mode = self.junction_mode(receiver.kind) == 1 ? 'all' : 'any'
                    value := self.hold_argument(self.build_junction(`{mode}[{value.kind}]`, [value], share=true))
            inputs.append(value)
        let result = try self.distribute_call(member, kind, None, '@text', inputs, distributed)
        self.release_temporaries(start)
        return Ok(result)

    fn lower_text_member(self, receiver: Operand, member: Node, token: Token, projected: string = '',
                         prepared: list[Operand] = []) -> Result[Operand, CodegenError]:
        let info = self.kinds.get(key(member.kind, member.token, member.value))
        if info is not Annotation:
            return Err(unsupported(member))
        # A callback emits one scalar, while the shared module annotation
        # describes the whole lifted result. Do not change the shared index.
        let annotation = (projected != '' and info.reference_module in ['@junction-member', '@text-member'] ?
            Annotation { ...info, reference_module: '@text-member', inferred: projected } : info)
        if annotation.reference_module != '@text-member':
            return Err(unsupported(member))
        if prepared.len() == 0:
            for child in member.children:
                if child.kind == 'SpreadExpression':
                    let start = self.managed_slots.len()
                    let stable = self.hold_argument(receiver)
                    let values = [stable]
                    let origins: list[Node] = []
                    for argument in member.children:
                        if argument.kind == 'SpreadExpression':
                            let part = Node(member.kind, member.value, member.token, [argument])
                            for value in (try self.builtin_operands(part, origins=origins)):
                                values.append(value)
                        else:
                            values.append(self.hold_argument(try self.expression(collection_argument(argument))))
                            origins.append(argument)
                    let call = Node(member.kind, member.value, member.token, origins)
                    let result = try self.lower_text_member(stable, call, token, projected, values)
                    self.release_temporaries(start)
                    return Ok(result)
        if receiver.kind == 'string':
            return self.lower_string_member(receiver, member, annotation, token, prepared)
        if receiver.kind == 'char':
            return self.lower_char_member(receiver, member.value, annotation.inferred)
        if floating(receiver.kind) and member.value == 'to_string' and member.children.len() == 1:
            let argument = collection_argument(member.children.get(0))
            let digits = prepared.len() > 0 ? prepared.get(1) : try self.expression(argument)
            let precision = try self.coerce(digits, 'int64', argument)
            let value = try self.coerce(receiver, 'float64', member)
            let text = self.output(`call ptr @sigil_float_fixed(double {value}, i64 {precision})`)
            self.check_text_argument(self.output(`icmp eq ptr {text}, null`), 'float.to_string', precision, 100, 2, token)
            return Ok(Operand { kind: 'string', value: text, owned: true })
        return Err(unsupported(member))

    fn lower_string_member(self, receiver: Operand, member: Node, annotation: Annotation, token: Token,
                           prepared: list[Operand]) -> Result[Operand, CodegenError]:
        let method = member.value
        if method == 'split_once':
            return self.split_text_once(receiver, member, annotation.inferred, token, prepared)
        let start = self.managed_slots.len()
        let source = receiver.value
        if member.children.len() > 0:
            let _ = self.hold_temporary(Operand { kind: 'string', value: self.retain(receiver), owned: true })
        let parameters = [`ptr {source}`]
        # Evaluate arguments in source order, but pass them in signature order.
        for _ in 0..member.children.len():
            parameters.append('')
        let number = '0'
        for index in 0..member.children.len():
            let argument = member.children.get(index)
            let position = index
            if argument.kind == 'NamedArgument':
                let shape = text_method('string', method, member.children.len(), member.token)
                if shape is not Signature:
                    return Err(unsupported(argument))
                position := shape.parameter_index(argument.value)
                if position < 0:
                    return Err(unsupported(argument))
            let child = collection_argument(argument)
            let kind = match method:
                'join' => 'list[string]'
                'slice' or 'repeat' => 'int64'
                'pad_start' or 'pad_end' => position == 0 ? 'int64' : 'char'
                _ => 'string'
            let operand = prepared.len() > 0 ? prepared.get(index + 1) : try self.expression(child)
            let converted = try self.coerce(operand, kind, child)
            parameters.set(position + 1, `{self.layouts.llvm_type(kind)} {converted}`)
            if position == 0 and kind == 'int64':
                number := converted
            if self.needs_storage(kind):
                let _ = self.hold_temporary(Operand { kind: kind, value: self.retain(operand), owned: true })
        if annotation.variant == 'slice-tail':
            parameters.append('i64 9223372036854775807')
        else if annotation.variant == 'pad-space':
            parameters.append('i32 32')
        if method in ['split', 'lines']:
            self.element_types.add('string')
            parameters.append(`ptr @{element_operations('string')}`)
        let runtime = method == 'len' ? 'scalar_length' : method
        let result_kind = annotation.inferred
        let found_index = method in ['find', 'find_last']
        let output_type = result_kind == 'bool' ? 'i8' : found_index ? 'i64' : self.layouts.llvm_type(result_kind)
        let result = self.output(`call {output_type} @sigil_string_{runtime}({', '.join(parameters)})`)
        if method in ['split', 'replace']:
            self.check_text_argument(self.output(`icmp eq ptr {result}, null`), `string.{method}`, '0', 0, 0, token)
        else if method in ['repeat', 'pad_start', 'pad_end']:
            self.check_text_argument(self.output(`icmp eq ptr {result}, null`), `string.{method}`, number, 9223372036854775807, 2, token)
        if member.children.len() == 0:
            self.release(receiver)
        self.release_temporaries(start)
        if result_kind == 'bool':
            return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {result}, 0`) })
        if found_index:
            return Ok(self.option_index(result))
        return Ok(Operand { kind: result_kind, value: result, owned: self.needs_storage(result_kind) })

    fn split_text_once(self, receiver: Operand, member: Node, kind: string, token: Token, prepared: list[Operand]) -> Result[Operand, CodegenError]:
        let start = self.managed_slots.len()
        let source = self.hold_argument(receiver)
        let separator = prepared.len() > 0 ? prepared.get(1) : try self.expression(collection_argument(member.children.get(0)))
        let pair = sum_parts(kind).get(0)
        let pair_type = self.layouts.llvm_type(pair)
        let slot = self.entry_slot(pair_type)
        self.lines.append(`    store {pair_type} zeroinitializer, ptr {slot}`)
        let status = self.output(`call i8 @sigil_string_split_once(ptr {source.value}, ptr {separator.value}, ptr {slot})`)
        self.check_text_argument(self.output(`icmp eq i8 {status}, 0`), 'string.split_once', '0', 0, 0, token)
        self.release(separator)
        self.release_temporaries(start)
        let tag = self.output(`icmp eq i8 {status}, 1`)
        let payload = self.output(`load {pair_type}, ptr {slot}`)
        let ty = self.layouts.llvm_type(kind)
        let present = self.output(`insertvalue {ty} zeroinitializer, i1 {tag}, 0`)
        let result = self.output(`insertvalue {ty} {present}, {pair_type} {payload}, 1`)
        return Ok(Operand { kind: kind, value: result, owned: true })

    fn lower_char_member(self, receiver: Operand, method: string, kind: string) -> Result[Operand, CodegenError]:
        if kind == 'string':
            let text = self.output(`call ptr @sigil_char_{method}_text(i32 {receiver.value})`)
            return Ok(Operand { kind: 'string', value: text, owned: true })
        let result = self.output(`call i8 @sigil_char_{method}(i32 {receiver.value})`)
        return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {result}, 0`) })

    fn check_text_argument(self, invalid: string, name: string, argument: string, limit: int64, problem: int32, token: Token) -> None:
        let label = self.next_label()
        let operation = `.argument.{name}`
        self.constants.set(operation, name)
        let place = (token.line << 32) | token.column
        self.lines.append(`    br i1 {invalid}, label %text_invalid{label}, label %text_ready{label}`)
        self.lines.append(`text_invalid{label}:`)
        self.lines.append(`    call void @sigil_runtime_error(ptr @{operation}, i64 {argument}, i64 {limit}, i32 {problem}, ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    unreachable')
        self.lines.append(`text_ready{label}:`)
