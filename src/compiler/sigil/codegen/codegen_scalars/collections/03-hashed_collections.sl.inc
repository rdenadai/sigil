    fn collection_length(self, receiver: Operand) -> string:
        let family = self.layouts.reference_family(receiver.kind)
        return family == 'list' ? self.list_length(receiver.value) :
            self.output(`call i64 @sigil_{family}_len(ptr {receiver.value})`)

    fn element_argument(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let value = try self.convert(try self.expression(node), kind, node)
        return Ok(Operand { ...value, value: self.retain(value), owned: self.needs_storage(kind) })

    fn hashed_literal(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let mapping = map_parts(kind)
        let mapped = mapping.len() == 2
        let key_kind = mapped ? mapping.get(0) : set_element(kind)
        if key_kind == '' or not self.layouts.available(kind):
            return Err(unsupported(node))
        self.element_types.add(key_kind)
        let key_ops = element_operations(key_kind)
        let value_kind = mapped ? mapping.get(1) : ''
        let pointer = ''
        if mapped:
            self.element_types.add(value_kind)
            let value_ops = element_operations(value_kind)
            pointer := self.output(`call ptr @sigil_map_new(ptr @{key_ops}, ptr @{value_ops}, ptr null, ptr null, i64 0)`)
        else:
            pointer := self.output(`call ptr @sigil_set_new(ptr @{key_ops}, ptr null, i64 0)`)
        self.guard(self.output(`icmp eq ptr {pointer}, null`), '.out_of_memory', node.token)
        let owner = Operand { kind: kind, value: pointer, owned: true }
        if node.children.len() == 0:
            return Ok(owner)
        self.hold_temporary(owner)
        let key_slot = self.entry_slot(self.layouts.element_storage_type(key_kind))
        let value_slot = mapped ? self.entry_slot(self.layouts.element_storage_type(value_kind)) : ''
        # Hash and equality callbacks may replace a later source binding.
        # Evaluate the literal in source order before running the callbacks.
        let staged = self.equality_uses_method(key_kind)
        let held = self.managed_slots.len()
        let keys: list[Operand] = []
        let values: list[Operand] = []
        if staged:
            for item in node.children:
                let key_node = mapped ? item.children.get(0) : item
                keys.append(self.hold_argument(try self.element_argument(key_node, key_kind)))
                if mapped:
                    values.append(self.hold_argument(try self.element_argument(item.children.get(1), value_kind)))
        for index in 0..node.children.len():
            let item = node.children.get(index)
            let start = self.managed_slots.len()
            let key_node = mapped ? item.children.get(0) : item
            let needle = staged ? keys.get(index) : try self.element_argument(key_node, key_kind)
            self.store_element(key_slot, key_kind, needle.value)
            let status = ''
            if mapped:
                if needle.owned:
                    self.hold_temporary(needle)
                let value = staged ? values.get(index) : try self.element_argument(item.children.get(1), value_kind)
                self.store_element(value_slot, value_kind, value.value)
                self.native_declarations.set('sigil_map_set', 'declare i8 @sigil_map_set(ptr, ptr, ptr)')
                status := self.output(`call i8 @sigil_map_set(ptr {pointer}, ptr {key_slot}, ptr {value_slot})`)
                self.release(value)
                self.release_temporaries(start)
            else:
                status := self.output(`call i8 @sigil_set_add(ptr {pointer}, ptr {key_slot})`)
                self.release(needle)
            self.check_status(status, item.token)
        self.release_temporaries(held)
        let _ = self.managed_slots.pop()
        return Ok(owner)

    # Only identical local names in a single expression can be read once here.
    # Exclude calls, global slots, computed keys and user-defined key operations.
    fn local_counter_update(self, node: Node, receiver: string) -> bool:
        let parts = map_parts(receiver)
        if parts != ['string', 'int64'] or node.children.len() != 1 or node.value not in self.values:
            return false
        let update = node.children.get(0)
        if update.kind != 'CallExpression' or update.value != 'set' or update.children.len() != 2:
            return false
        let name = update.children.get(0)
        let addition = update.children.get(1)
        if (name.kind != 'Identifier' or name.value not in self.values or addition.kind != 'BinaryExpression' or
            addition.value != '+' or addition.children.len() != 2):
            return false
        let lookup = addition.children.get(0)
        let step = addition.children.get(1)
        if (lookup.kind != 'ClassMemberAccess' or lookup.value != node.value or lookup.children.len() != 1 or
            step.kind != 'IntegerLiteral' or step.value != '1'):
            return false
        let read = lookup.children.get(0)
        if read.kind != 'CallExpression' or read.value != 'get' or read.children.len() != 2:
            return false
        let other = read.children.get(0)
        let fallback = read.children.get(1)
        return (other.kind == 'Identifier' and other.value == name.value and
                fallback.kind == 'IntegerLiteral' and fallback.value == '0')

    fn increment_counter(self, receiver: Operand, node: Node) -> Result[Operand, CodegenError]:
        let args = node.children.get(0).children
        let needle = try self.element_argument(args.get(0), 'string')
        let slot = self.entry_slot('ptr')
        self.store_element(slot, 'string', needle.value)
        self.native_declarations.set('sigil_map_increment_i64', 'declare i8 @sigil_map_increment_i64(ptr, ptr)')
        let status = self.output(`call i8 @sigil_map_increment_i64(ptr {receiver.value}, ptr {slot})`)
        self.release(needle)
        self.guard(self.output(`icmp eq i8 {status}, 2`), '.integer_overflow', args.get(1).token)
        self.check_status(status, node.token)
        return Ok(Operand { kind: 'none', value: '' })

    fn hashed_member(self, receiver: Operand, member: Node, token: Token) -> Result[Operand, CodegenError]:
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let owner = Operand { ...receiver, value: self.retain(receiver), owned: true }
        self.hold_temporary(owner)
        if member.value == 'contains' and junction_kind(self.node_kind(member)):
            let item = self.hold_argument(try self.expression(collection_argument(member.children.get(map_needle_index(member.children)))))
            let indexes: set[int64] = {1}
            let result = try self.distribute_call(member, self.node_kind(member), None, '@hashed', [owner, item], indexes)
            self.release_temporaries(start)
            return Ok(result)
        let supplied: list[Operand] = []
        let spread = false
        for argument in member.children:
            spread := spread or argument.kind == 'SpreadExpression'
        if spread:
            let sources: list[Node] = []
            for argument in member.children:
                if member.value == 'contains' and argument.kind == 'NamedArgument' and argument.value == 'by':
                    continue
                sources.append(collection_argument(argument))
            supplied.append(owner)
            for value in (try self.builtin_operands(Node(member.kind, member.value, member.token, sources))):
                supplied.append(value)
        else if member.value != 'contains':
            for argument in member.children:
                if argument.kind == 'NamedArgument':
                    supplied.append(owner)
                    for value in (try self.named_collection_operands(member, 'key')):
                        supplied.append(value)
                    break
        let result = try self.hashed_operation(owner, member, token, supplied)
        self.release_temporaries(start)
        return Ok(result)

    fn junction_hashed_receiver(self, kind: string) -> bool:
        if not junction_kind(kind):
            return self.layouts.reference_family(kind) in ['map', 'set']
        for member in junction_parts(kind):
            if not self.junction_hashed_receiver(member):
                return false
        return true

    fn hashed_operation(self, receiver: Operand, member: Node, token: Token, supplied: list[Operand] = [],
                        returned: string = '') -> Result[Operand, CodegenError]:
        let family = self.layouts.reference_family(receiver.kind)
        let name = member.value
        let pointer = receiver.value
        if name == 'len':
            return Ok(Operand { kind: 'int64', value: self.collection_length(receiver) })
        if name == 'clear':
            self.check_status(self.output(`call i8 @sigil_{family}_clear(ptr {pointer})`), token)
            return Ok(Operand { kind: 'none', value: '' })
        if family == 'map' and name in ['keys', 'values']:
            let value = self.output(`call ptr @sigil_map_{name}(ptr {pointer})`)
            self.guard(self.output(`icmp eq ptr {value}, null`), '.out_of_memory', token)
            return Ok(Operand { kind: self.node_kind(member), value: value, owned: true })
        if member.children.len() == 0 and supplied.len() < 2:
            return Err(unsupported(member))
        let mapped = family == 'map'
        let mapping = map_parts(receiver.kind)
        let variant = self.kinds.get(key(member.kind, member.token, member.value))
        let by_value = variant is Annotation and variant.variant == 'contains-value'
        let key_kind = mapped ? mapping.get(by_value ? 1 : 0) : set_element(receiver.kind)
        let needle = (supplied.len() > 1 ? try self.convert(supplied.get(1), key_kind, member) :
                      try self.element_argument(collection_argument(member.children.get(map_needle_index(member.children))), key_kind))
        let key_slot = self.entry_slot(self.layouts.element_storage_type(key_kind))
        self.store_element(key_slot, key_kind, needle.value)
        let arguments = `ptr {pointer}, ptr {key_slot}`
        if name == 'contains':
            let callee = by_value ? 'sigil_map_value_contains' : `sigil_{family}_contains`
            let status = self.output(`call i8 @{callee}({arguments})`)
            self.release(needle)
            return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {status}, 0`) })
        if not mapped:
            if name not in ['add', 'remove']:
                return Err(unsupported(member))
            let operation = name == 'add' ? 'add' : 'discard'
            let status = self.output(`call i8 @sigil_set_{operation}({arguments})`)
            self.release(needle)
            self.check_status(status, token)
            return Ok(Operand { kind: 'bool', value: self.output(`icmp eq i8 {status}, 1`) })
        let start = self.managed_slots.len()
        if needle.owned:
            self.hold_temporary(needle)
        let result = try self.map_operation(member, mapping.get(1), arguments, token, supplied, returned)
        self.release_temporaries(start)
        return Ok(result)

    fn map_operation(self, member: Node, kind: string, arguments: string, token: Token, supplied: list[Operand],
                     returned: string) -> Result[Operand, CodegenError]:
        let name = member.value
        if name not in ['get', 'set', 'remove']:
            return Err(unsupported(member))
        let storage = self.layouts.element_storage_type(kind)
        let slot = self.entry_slot(storage)
        let filled = supplied.len() > 0 ? supplied.len() == 3 : member.children.len() == 2
        if filled:
            let value = (supplied.len() > 2 ? try self.convert(supplied.get(2), kind, member) :
                         try self.element_argument(member.children.get(1), kind))
            self.store_element(slot, kind, supplied.len() > 2 and name == 'get' ? self.retain(value) : value.value)
            if name == 'set':
                self.native_declarations.set('sigil_map_set', 'declare i8 @sigil_map_set(ptr, ptr, ptr)')
                let status = self.output(`call i8 @sigil_map_set({arguments}, ptr {slot})`)
                self.release(value)
                self.check_status(status, token)
                return Ok(Operand { kind: 'none', value: '' })
        else:
            self.lines.append(`    store {storage} zeroinitializer, ptr {slot}`)
        if name == 'get':
            self.native_declarations.set('sigil_map_get', 'declare i8 @sigil_map_get(ptr, ptr, ptr)')
        let operation = name == 'get' ? 'get' : 'take'
        let status = self.output(`call i8 @sigil_map_{operation}({arguments}, ptr {slot})`)
        if name == 'remove':
            self.check_status(status, token)
        let payload = self.load_element(slot, kind)
        let result_kind = returned == '' ? self.node_kind(member) : returned
        if result_kind == kind:
            return Ok(Operand { kind: kind, value: payload, owned: self.needs_storage(kind) })
        let ty = self.layouts.llvm_type(result_kind)
        let present = self.output(`icmp eq i8 {status}, 1`)
        let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 {present}, 0`)
        let result = self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(kind)} {payload}, 1`)
        return Ok(Operand { kind: result_kind, value: result, owned: self.needs_storage(result_kind) })
