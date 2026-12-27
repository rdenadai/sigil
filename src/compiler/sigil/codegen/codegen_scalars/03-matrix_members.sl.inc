    fn matrix_member(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let held = self.hold_argument(receiver)
        let value = try self.matrix_operation_member(held, member, token)
        self.release_temporaries(start)
        return Ok(value)

    fn matrix_header(self, matrix: string, index: int64, ty: string) -> string:
        let slot = self.output(`getelementptr inbounds {MATRIX_HEADER}, ptr {matrix}, i32 0, i32 {index}`)
        return self.output(`load {ty}, ptr {slot}`)

    fn matrix_operation_member(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        let matrix = receiver.value
        let element = matrix_element_kind(receiver.kind)
        let name = member.value
        if name in ['rank', 'size']:
            return Ok(Operand { kind: 'int64', value: self.matrix_header(matrix, name == 'rank' ? 1 : 2, 'i64') })
        if name == 'dtype':
            return Ok(self.literal_text(element))
        if name == 'shape':
            self.element_types.add('int64')
            self.native_declarations.set('sigil_matrix_shape', 'declare ptr @sigil_matrix_shape(ptr, ptr)')
            let shape = self.output(`call ptr @sigil_matrix_shape(ptr {matrix}, ptr @{element_operations('int64')})`)
            return Ok(Operand { kind: 'list[int64]', value: shape, owned: true })
        if name in ['get', 'set']:
            return self.matrix_element_access(receiver, member, element, token)
        if name == 'convert':
            let kind = self.node_kind(member)
            let result = sum_parts(kind)
            if result.len() != 2:
                return Err(unsupported(member))
            let dtype = self.matrix_dtype(matrix_element_kind(result.get(0)))
            if dtype < 0 or dtype > 5:
                return Err(unsupported(member))
            let ty = self.layouts.llvm_type(kind)
            let slot = self.matrix_result_slot(ty)
            self.native_declarations.set('sigil_matrix_convert', 'declare void @sigil_matrix_convert(ptr, i32, ptr)')
            self.matrix_position(token)
            self.lines.append(`    call void @sigil_matrix_convert(ptr {matrix}, i32 {dtype}, ptr {slot})`)
            return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`), owned: true })
        if name in ['copy', 'transpose', 'reshape', 'permute_axes', 'squeeze', 'expand_dims', 'flip', 'repeat', 'diagonal', 'nonzero']:
            let callee = `sigil_matrix_{name}`
            let parameters = 'ptr'
            let arguments = `ptr {matrix}`
            if name in ['reshape', 'permute_axes']:
                let shape = self.hold_argument(try self.matrix_indices(collection_argument(member.children.get(0))))
                parameters := 'ptr, ptr'
                arguments := `ptr {matrix}, ptr {shape.value}`
            else if name in ['squeeze', 'expand_dims', 'flip']:
                let child = collection_argument(member.children.get(0))
                let axis = try self.coerce(try self.expression(child), 'int64', child)
                parameters := 'ptr, i64'
                arguments := `ptr {matrix}, i64 {axis}`
            else if name == 'repeat':
                let times = self.matrix_member_argument(member, 'count', 0)
                let along = self.matrix_member_argument(member, 'axis', 1)
                let count = try self.coerce(try self.expression(times), 'int64', times)
                let axis = try self.coerce(try self.expression(along), 'int64', along)
                parameters := 'ptr, i64, i64'
                arguments := `ptr {matrix}, i64 {count}, i64 {axis}`
            self.native_declarations.set(callee, `declare ptr @{callee}({parameters})`)
            self.matrix_position(token)
            let value = self.output(`call ptr @{callee}({arguments})`)
            return Ok(Operand { kind: name == 'nonzero' ? 'Matrix[int64]' : receiver.kind, value: value, owned: true })
        return self.matrix_numeric_member(receiver, member, element, token)

    fn matrix_element_access(self, receiver: Operand, member: Node, element: string, token: Token) -> Result[Operand, CodegenError]:
        let writing = member.value == 'set'
        let indices = self.matrix_member_argument(member, 'indices', 0)
        let written = indices.kind == 'ListLiteral'
        for part in indices.children:
            if part.kind == 'SpreadExpression':
                written := false
        let positions: list[string] = []
        let list_value = ''
        if written:
            for part in indices.children:
                positions.append(try self.coerce(try self.expression(part), 'int64', part))
        else:
            list_value := self.hold_argument(try self.matrix_indices(indices)).value
        let stored = ''
        if writing:
            let value = self.matrix_member_argument(member, 'value', 1)
            stored := try self.coerce(try self.expression(value), element, value)
        let place = ''
        if written:
            place := self.matrix_written_address(receiver.value, element, positions, writing, token)
        else:
            self.native_declarations.set('sigil_matrix_element', 'declare ptr @sigil_matrix_element(ptr, ptr, i8)')
            self.matrix_position(token)
            place := self.output(`call ptr @sigil_matrix_element(ptr {receiver.value}, ptr {list_value}, i8 {writing ? 1 : 0})`)
        if writing:
            self.store_element(place, element, stored)
            return Ok(Operand { kind: 'none', value: '0' })
        return Ok(Operand { kind: element, value: self.load_element(place, element) })

    fn matrix_member_argument(self, member: Node, name: string, position: int64) -> Node:
        let index: int64 = 0
        for argument in member.children:
            if argument.kind == 'NamedArgument':
                if argument.value == name:
                    return collection_argument(argument)
            else if argument.kind != 'TypeArguments':
                if index == position:
                    return argument
                index += 1
        return Node('', '', member.token, [])

    fn matrix_indices(self, node: Node) -> Result[Operand, CodegenError]:
        return self.widen_matrix_indices(try self.expression(node), node)

    fn widen_matrix_indices(self, source: Operand, node: Node) -> Result[Operand, CodegenError]:
        if source.kind == 'list[int64]':
            return Ok(source)
        let element = list_element(source.kind)
        if element not in ['int8', 'int32']:
            return Err(unsupported(node))
        self.element_types.add('int64')
        let operations = element_operations('int64')
        let target = self.output(`call ptr @sigil_list_new(ptr @{operations}, ptr null, i64 0)`)
        let failed = self.output(`icmp eq ptr {target}, null`)
        self.guard(failed, '.out_of_memory', node.token)
        let length = self.list_length(source.value)
        let original = self.entry_slot(self.layouts.element_storage_type(element))
        let converted = self.entry_slot('i64')
        let index_slot = self.entry_slot('i64')
        let label = self.next_label()
        self.lines.append(`    store i64 0, ptr {index_slot}`)
        self.lines.append(`    br label %matrix_indices{label}`)
        self.lines.append(`matrix_indices{label}:`)
        let index = self.output(`load i64, ptr {index_slot}`)
        let available = self.output(`icmp ult i64 {index}, {length}`)
        self.lines.append(`    br i1 {available}, label %matrix_index{label}, label %matrix_indices_end{label}`)
        self.lines.append(`matrix_index{label}:`)
        self.lines.append(`    call i8 @sigil_list_get(ptr {source.value}, i64 {index}, ptr {original})`)
        let item = self.load_element(original, element)
        let widened = try self.coerce(Operand { kind: element, value: item }, 'int64', node)
        self.store_element(converted, 'int64', widened)
        let appended = self.output(`call i8 @sigil_list_append(ptr {target}, ptr {converted})`)
        self.check_status(appended, node.token)
        let next = self.output(`add nuw i64 {index}, 1`)
        self.lines.append(`    store i64 {next}, ptr {index_slot}`)
        self.lines.append(`    br label %matrix_indices{label}`)
        self.lines.append(`matrix_indices_end{label}:`)
        self.release(source)
        return Ok(Operand { kind: 'list[int64]', value: target, owned: true })

    fn matrix_written_address(self, matrix: string, element: string, positions: list[string], writing: bool, token: Token) -> string:
        let label = self.next_label()
        let count = positions.len()
        let rank = self.matrix_header(matrix, 1, 'i64')
        let ranked = self.output(`icmp eq i64 {rank}, {count}`)
        self.lines.append(`    br i1 {ranked}, label %matrix_ranked{label}, label %matrix_invalid{label}`)
        self.lines.append(`matrix_ranked{label}:`)
        let valid = 'true'
        if writing:
            let frozen = self.matrix_header(matrix, 4, 'i8')
            valid := self.output(`icmp eq i8 {frozen}, 0`)
        let offset = '0'
        for axis in 0..count:
            let slot = self.output(`getelementptr inbounds {MATRIX_HEADER}, ptr {matrix}, i32 0, i32 6, i64 {axis}`)
            let width = self.output(`load i64, ptr {slot}`)
            let at = positions.get(axis)
            let inside = self.output(`icmp ult i64 {at}, {width}`)
            valid := self.output(`and i1 {valid}, {inside}`)
            let prefix = self.output(`mul i64 {offset}, {width}`)
            offset := self.output(`add i64 {prefix}, {at}`)
        self.lines.append(`    br i1 {valid}, label %matrix_element{label}, label %matrix_invalid{label}`)
        self.lines.append(`matrix_invalid{label}:`)
        let array_type = `[{count} x i64]`
        let indices = self.entry_slot(array_type)
        for axis in 0..count:
            let slot = self.output(`getelementptr inbounds {array_type}, ptr {indices}, i32 0, i64 {axis}`)
            self.lines.append(`    store i64 {positions.get(axis)}, ptr {slot}`)
        self.matrix_position(token)
        self.native_declarations.set('sigil_matrix_access_error', 'declare void @sigil_matrix_access_error(ptr, ptr, i64, i8)')
        self.lines.append(`    call void @sigil_matrix_access_error(ptr {matrix}, ptr {indices}, i64 {count}, i8 {writing ? 1 : 0})`)
        self.lines.append('    unreachable')
        self.lines.append(`matrix_element{label}:`)
        let data = self.matrix_header(matrix, 5, 'ptr')
        return self.output(`getelementptr inbounds {self.layouts.element_storage_type(element)}, ptr {data}, i64 {offset}`)
