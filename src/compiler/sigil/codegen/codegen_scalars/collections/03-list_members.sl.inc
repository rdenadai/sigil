    fn entry_slot(self, ty: string) -> string:
        let slot = `%slot{self.next_label()}`
        self.allocations.append(`    {slot} = alloca {ty}`)
        return slot

    fn hold_temporary(self, value: Operand) -> string:
        let ty = self.layouts.llvm_type(value.kind)
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} {value.value}, ptr {slot}`)
        self.managed_slots.append(StorageSlot { kind: value.kind, address: slot })
        return slot

    fn release_temporaries(self, start: int64) -> None:
        self.unwind(start)
        loop self.managed_slots.len() > start:
            let _ = self.managed_slots.pop()

    fn check_status(self, status: string, token: Token) -> None:
        let failed = self.output(`icmp eq i8 {status}, 0`)
        self.guard(failed, '.out_of_memory', token)

    fn junction_sequence_receiver(self, kind: string) -> bool:
        if not junction_kind(kind):
            return self.layouts.reference_family(kind) in ['list', 'array', 'tuple', 'string']
        for member in junction_parts(kind):
            if not self.junction_sequence_receiver(member):
                return false
        return true

    fn list_length(self, receiver: string) -> string:
        return self.output(`call i64 @.sigil.list.len(ptr {receiver})`)

    fn store_element(self, slot: string, kind: string, value: string) -> None:
        # A void call has no SSA value, but None occupies one byte when
        # passed to an element callback, including a junction write.
        let data = kind == 'none' ? '0' : refinement_storage(kind) == 'bool' ? self.output(`zext i1 {value} to i8`) : value
        self.lines.append(`    store {self.layouts.element_storage_type(kind)} {data}, ptr {slot}`)

    fn load_element(self, slot: string, kind: string) -> string:
        let value = self.output(`load {self.layouts.element_storage_type(kind)}, ptr {slot}`)
        return refinement_storage(kind) == 'bool' ? self.output(`trunc i8 {value} to i1`) : value

    fn list_spread(self, item: Node, kind: string, element: string) -> Result[Operand, CodegenError]:
        let source = item.children.get(0)
        let source_kind = self.node_kind(source)
        let source_element = list_element(source_kind)
        # The enclosing literal copies these bytes into a fresh list. Refinements use the same storage and ARC.
        if source_element == element or source_element != '' and refinement_storage(source_element) == refinement_storage(element):
            return self.expression(source)
        if source_element != '' and self.unit.analysis.records.accepts(element, source_element):
            return self.convert(try self.expression(source), kind, item)
        # The cursor writes the source representation. Convert only after
        # collecting it, since Option and Union elements have a different ABI.
        let spread = self.node_kind(item)
        let actual = list_element(spread)
        if actual == '':
            return Err(unsupported(item))
        self.element_types.add(actual)
        let iterator = try self.source_iterator(source, actual)
        if (iterator_element(source_kind) != '' or self.layouts.object_layout(source_kind) is LoweredClass or
            self.layouts.protocol_layout(source_kind) is LoweredProtocol):
            let collected = self.collect_iterator(iterator, `Result[{spread}, {PIPELINE_ERROR_KIND}]`, actual, item.token)
            return self.convert(try self.propagate_result(collected, item), kind, item)
        self.native_declarations.set('sigil_iterator_to_list', 'declare ptr @sigil_iterator_to_list(ptr, ptr)')
        let value = self.output(`call ptr @sigil_iterator_to_list(ptr {iterator.value}, ptr @{element_operations(actual)})`)
        return self.convert(Operand { kind: spread, value: value, owned: true }, kind, item)

    fn list_numeric_payload(self, node: Node, element: string) -> string:
        if not element.starts_with('Union[') or node.children.len() < 2:
            return ''
        if multiple_numeric_members(self.unit.analysis.records.arguments(element)):
            return ''
        let kinds: list[string] = []
        for item in node.children:
            if item.kind == 'SpreadExpression':
                return ''
            kinds.append(self.node_kind(item))
        let member = numeric_list_member(kinds)
        return member != '' and self.unit.analysis.records.accepts(element, member) ? member : ''

    fn list_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let element = list_element(kind)
        if element == '':
            return Err(unsupported(node))
        self.element_types.add(element)
        let ops = element_operations(element)
        # Room for the elements of the literal; a spread has a length that only the program knows.
        let room = node.children.len()
        for item in node.children:
            if item.kind == 'SpreadExpression':
                room := 0
        let pointer = self.output(`call ptr @sigil_list_new(ptr @{ops}, ptr null, i64 {room})`)
        let failed = self.output(`icmp eq ptr {pointer}, null`)
        self.guard(failed, '.out_of_memory', node.token)
        let list_value = Operand { kind: kind, value: pointer, owned: true }
        if node.children.len() > 0:
            self.hold_temporary(list_value)
            let slot = self.entry_slot(self.layouts.element_storage_type(element))
            let numeric = self.list_numeric_payload(node, element)
            for item in node.children:
                if item.kind == 'SpreadExpression':
                    let spread = try self.list_spread(item, kind, element)
                    self.native_declarations.set('sigil_list_extend', 'declare i8 @sigil_list_extend(ptr, ptr)')
                    let status = self.output(`call i8 @sigil_list_extend(ptr {pointer}, ptr {spread.value})`)
                    self.release(spread)
                    self.check_status(status, item.token)
                    continue
                let actual = try self.expression(item)
                if numeric != '':
                    actual := try self.convert(actual, numeric, item)
                let value = try self.convert(actual, element, item)
                self.store_element(slot, element, value.value)
                let status = self.output(`call i8 @sigil_list_append(ptr {pointer}, ptr {slot})`)
                self.release(value)
                self.check_status(status, item.token)
            let _ = self.managed_slots.pop()
        return Ok(list_value)

    fn check_index(self, receiver: Operand, index: string, name: string, token: Token) -> None:
        let family = self.layouts.reference_family(receiver.kind)
        let length = family == 'array' ? array_parts(receiver.kind).get(1) : self.collection_length(receiver)
        let relation = name == 'insert' ? 'ugt' : 'uge'
        let invalid = self.output(`icmp {relation} i64 {index}, {length}`)
        let label = self.next_label()
        let operation = `.{family}.{name}`
        self.constants.set(operation, `{family}.{name}`)
        let place = (token.line << 32) | token.column
        self.lines.append(`    br i1 {invalid}, label %invalid_index{label}, label %valid_index{label}`)
        self.lines.append(`invalid_index{label}:`)
        self.lines.append(`    call void @sigil_runtime_error(ptr @{operation}, i64 {index}, i64 {length}, i32 1, ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    unreachable')
        self.lines.append(`valid_index{label}:`)

    fn check_indexed_status(self, status: string, receiver: Operand, index: string, name: string, token: Token) -> None:
        let failed = self.output(`icmp eq i8 {status}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {failed}, label %list_failed{label}, label %list_ready{label}`)
        self.lines.append(`list_failed{label}:`)
        self.check_index(receiver, index, name, token)
        self.trap('.out_of_memory', token)
        self.lines.append(`list_ready{label}:`)

    fn sequence_member(self, receiver: Operand, member: Node, token: Token, family: string) -> Result[Operand, CodegenError]:
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let held = member.value == 'sort' or receiver.owned and member.children.len() != 0
        for child in member.children:
            let argument = collection_argument(child)
            if argument.kind not in ['Identifier', 'IntegerLiteral', 'FloatLiteral', 'BooleanLiteral',
                                      'ByteLiteral', 'CharLiteral', 'StringLiteral', 'NoneLiteral']:
                held := true
                break
        let stable = held ? self.hold_argument(receiver) : receiver
        let element = family == 'list' ? list_element(receiver.kind) :
            family == 'tuple' ? variadic_tuple_element(receiver.kind) : array_parts(receiver.kind).get(0)
        let result = try self.sequence_operation(stable, member, element, token, family)
        if not held:
            self.release(receiver)
        self.release_temporaries(start)
        return Ok(result)

    fn sequence_operation(self, receiver: Operand, member: Node, element: string, token: Token, family: string) -> Result[Operand, CodegenError]:
        let sequence = receiver.value
        let name = member.value
        let supplied: Option[list[Operand]] = None
        let count = member.children.len()
        for child in member.children:
            if child.kind == 'NamedArgument' and name not in ['sort', 'search']:
                supplied := try self.named_collection_operands(member, 'index')
                break
            if child.kind == 'SpreadExpression':
                let expanded = try self.builtin_operands(member)
                count := expanded.len()
                supplied := expanded
                break
        if name == 'len':
            return Ok(Operand { kind: 'int64', value: self.collection_length(receiver) })
        if name == 'sort':
            return self.lower_list_sort(receiver, member, element, token)
        if name == 'search' and family == 'list':
            return self.lower_list_search(receiver, member, element)
        if name in ['clear', 'reverse']:
            let status = self.output(`call i8 @sigil_list_{name}(ptr {sequence})`)
            self.check_status(status, token)
            return Ok(Operand { kind: 'none', value: '' })
        if name in ['pop', 'pop_first']:
            return self.list_pop(receiver, member.value, element, token)
        let slot = self.entry_slot(self.layouts.element_storage_type(element))
        if name in ['append', 'contains']:
            let argument = member.children.get(0)
            let raw = supplied is list[Operand] ? supplied.get(0) : try self.expression(argument)
            if name == 'contains' and junction_kind(self.node_kind(member)):
                return self.distribute_binary(member, self.node_kind(member), receiver, raw)
            let value = try self.convert(raw, element, argument)
            self.store_element(slot, element, value.value)
            let status = self.output(`call i8 @sigil_{family}_{name}(ptr {sequence}, ptr {slot})`)
            self.release(value)
            if name == 'contains':
                return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {status}, 0`) })
            self.check_status(status, token)
            return Ok(Operand { kind: 'none', value: '' })
        if name not in ['get', 'remove', 'set', 'insert']:
            return Err(unsupported(member))
        let first = member.children.get(0)
        let position = supplied is list[Operand] ? supplied.get(0) : try self.expression(first)
        if name == 'get' and count == 1 and junction_kind(position.kind):
            return self.distribute_binary(member, self.node_kind(member), receiver, position)
        let index = try self.coerce(position, 'int64', first)
        let arguments = `ptr {sequence}, i64 {index}, ptr {slot}`
        if (family == 'list' and name == 'get' and count == 1 and
            element in ['int8', 'int32', 'int64', 'byte', 'list[int8]', 'list[int32]', 'list[int64]', 'list[byte]'] and
            self.proven_site(member.token, receiver.kind, 'get')):
            # Proven nonempty and in bounds. The receiver remains held
            # throughout the index evaluation, as in the checked accessor.
            let data_slot = self.output(`getelementptr inbounds %sigil.list, ptr {sequence}, i32 0, i32 7`)
            let data = self.output(`load ptr, ptr {data_slot}`)
            let ty = self.layouts.element_storage_type(element)
            let address = self.output(`getelementptr inbounds {ty}, ptr {data}, i64 {index}`)
            let item = Operand { kind: element, value: self.load_element(address, element) }
            # Match sigil_list_get's copy before releasing a temporary owner.
            return Ok(Operand { ...item, value: self.retain(item), owned: self.needs_storage(element) })
        if family == 'array' and name == 'get' and count == 1 and not self.needs_storage(element):
            self.check_index(receiver, index, name, token)
            return Ok(self.read_array_element(receiver, index, element))
        if name == 'get' and count == 2:
            let fallback = supplied is list[Operand] ? member : member.children.get(1)
            let raw = supplied is list[Operand] ? supplied.get(1) : try self.expression(fallback)
            let value = try self.convert(raw, element, fallback)
            self.store_element(slot, element, self.retain(value))
            let access = list_access_name(element, 'get')
            let get_or = family == 'array' ? 'sigil_array_get_or' : access == 'sigil_list_get' ? 'sigil_list_get_or' : access
            let _ = self.output(`call i8 @{get_or}({arguments})`)
            return Ok(Operand { kind: element, value: self.load_element(slot, element), owned: self.needs_storage(element) })
        if name in ['set', 'insert']:
            let item = supplied is list[Operand] ? member : member.children.get(1)
            let raw = supplied is list[Operand] ? supplied.get(1) : try self.expression(item)
            let value = try self.convert(raw, element, item)
            self.store_element(slot, element, value.value)
            let access = family == 'array' ? 'sigil_array_set' : name == 'set' ? list_access_name(element, 'set') : 'sigil_list_insert'
            let status = self.output(`call i8 @{access}({arguments})`)
            self.release(value)
            self.check_indexed_status(status, receiver, index, name, token)
            return Ok(Operand { kind: 'none', value: '' })
        let access = family == 'array' ? 'sigil_array_get' : family == 'tuple' ? 'sigil_tuple_get' :
            name == 'remove' ? 'sigil_list_pop' : list_access_name(element, 'get')
        let status = self.output(`call i8 @{access}({arguments})`)
        self.check_indexed_status(status, receiver, index, name, token)
        return Ok(Operand { kind: element, value: self.load_element(slot, element), owned: self.needs_storage(element) })

    fn list_pop(self, receiver: Operand, name: string, element: string, token: Token) -> Result[Operand, CodegenError]:
        let ty = self.layouts.element_storage_type(element)
        let slot = self.entry_slot(ty)
        self.lines.append(`    store {ty} zeroinitializer, ptr {slot}`)
        let operation = name == 'pop' ? 'pop_last' : 'pop_first'
        let status = self.output(`call i8 @sigil_list_{operation}(ptr {receiver.value}, ptr {slot})`)
        self.check_status(status, token)
        let present = self.output(`icmp eq i8 {status}, 1`)
        let kind = `Option[{element}]`
        let option_ty = self.layouts.llvm_type(kind)
        let payload = self.load_element(slot, element)
        let tagged = self.output(`insertvalue {option_ty} zeroinitializer, i1 {present}, 0`)
        let value = self.output(`insertvalue {option_ty} {tagged}, {self.layouts.payload_type(element)} {payload}, 1`)
        return Ok(Operand { kind: kind, value: value, owned: true })

    # Named collection calls bind at most an index/key and a value/fallback.
    # Hold values in source order, then project the two formal slots.
    fn named_collection_operands(self, member: Node, first: string) -> Result[list[Operand], CodegenError]:
        let values: list[Operand] = []
        for child in member.children:
            values.append(self.hold_argument(try self.expression(collection_argument(child))))
        if values.len() == 2:
            let initial = member.children.get(0)
            if initial.kind == 'NamedArgument' and initial.value != first:
                values.reverse()
        return Ok(values)
