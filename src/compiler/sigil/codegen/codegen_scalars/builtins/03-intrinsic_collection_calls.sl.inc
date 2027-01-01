    fn unique_collection_value(self, callee: string, node: Node) -> Result[Operand, CodegenError]:
        let source = node.children.get(0)
        if source.kind in ['NamedArgument', 'SpreadExpression']:
            return Err(unsupported(source))
        # Keep the reference count observable at the call site.
        let operand = try self.expression(source)
        let accepted = callee == 'sigil_object_held_once' ? 'class' : 'list'
        if self.layouts.reference_family(operand.kind) != accepted:
            return Err(unsupported(source))
        let values = `ptr {operand.value}`
        let parameters = 'ptr'
        if callee == 'sigil_item_held_once':
            let index = node.children.get(1)
            # Reading the index cannot call code that might release the borrowed list.
            if index.kind not in ['Identifier', 'IntegerLiteral'] or self.layouts.reference_family(list_element(operand.kind)) != 'class':
                return Err(unsupported(node))
            let position = try self.coerce(try self.expression(index), 'int64', index)
            self.check_index(operand, position, 'get', node.token)
            values := `{values}, i64 {position}`
            parameters := 'ptr, i64'
        self.native_declarations.set(callee, `declare zeroext i8 @{callee}({parameters})`)
        let status = self.output(`call i8 @{callee}({values})`)
        self.release(operand)
        return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {status}, 0`) })

    fn collection_value_operation(self, callee: string, values: list[Operand], node: Node) -> Result[Operand, CodegenError]:
        let kind = values.get(0).kind
        let equality = callee == 'sigil_values_equal'
        if not equality and not self.layouts.hashable(kind, payload=true):
            return Err(unsupported(node))
        self.element_types.add(kind)
        let arguments = [`ptr @{element_operations(kind)}`]
        for operand in values:
            let slot = self.entry_slot(self.layouts.element_storage_type(kind))
            self.store_element(slot, kind, operand.value)
            arguments.append(`ptr {slot}`)
        let result_type = equality ? 'i8' : 'i64'
        let parameters = equality ? 'ptr, ptr, ptr' : 'ptr, ptr'
        let returned = equality ? 'zeroext i8' : 'i64'
        self.native_declarations.set(callee, `declare {returned} @{callee}({parameters})`)
        let result = self.output(`call {result_type} @{callee}({', '.join(arguments)})`)
        if equality:
            return Ok(Operand { kind: 'bool', value: self.output(`icmp ne i8 {result}, 0`) })
        return Ok(Operand { kind: 'int64', value: result })

    # The slot lives through RHS evaluation, including calls which can
    # replace its value. Mark only a direct update of the identical path.
    replacing_call: Option[Node] = None
    replacing_address: string = ''

    fn update_receiver(self, assignment: Node, slot: StorageSlot) -> Option[Node]:
        if assignment.token.kind != ':=' or assignment.children.len() != 2:
            return None
        let target = assignment.children.get(0)
        let path = target
        let access = assignment.children.get(1)
        loop access.kind == 'ClassMemberAccess' and access.children.len() == 1 and access.value == path.value:
            let next = access.children.get(0)
            if path.children.len() == 0:
                if next.kind != 'CallExpression' or not self.unit.analysis.records.persistent_collection(slot.kind):
                    return None
                # Hash and equality callbacks can observe fields and globals
                # while a map or set is being updated, but cannot read locals.
                if target.kind == 'Identifier' and self.values.contains(target.value):
                    return next
                let root = self.values.get(target.value)
                if root is StorageSlot and self.unit.analysis.records.persistent_collection(root.kind):
                    return next
                let layout = self.layouts.object_layout(slot.kind)
                if layout is LoweredClass and layout.source.node.value == 'PersistentVector':
                    return next
                let parts = self.unit.analysis.records.arguments(slot.kind)
                if parts.len() != 0 and parts.get(0) in ['bool', 'byte', 'char', 'complex', 'float32', 'float64', 'int8', 'int32', 'int64', 'string']:
                    return next
                return None
            if path.kind != 'ClassMemberAccess' or path.children.len() != 1:
                return None
            path := path.children.get(0)
            access := next
        return None

    fn replacement_value(self, node: Node, slot: StorageSlot, before: string) -> Result[Operand, CodegenError]:
        let outer = self.replacing_call
        let address = self.replacing_address
        self.replacing_call := self.update_receiver(node, slot)
        self.replacing_address := slot.address
        let result = self.assignment_value(node, slot.kind, before)
        self.replacing_call := outer
        self.replacing_address := address
        return result

    fn persistent_dispatch(self, layout: LoweredClass, member: Node, held: string, fallback: string) -> string:
        let selected = self.replacing_call
        if selected is not Node or selected is not member:
            return fallback
        let name = layout.source.name
        let update = `{member.value}_in_place`
        if not self.unit.analysis.records.persistent_collection(name) or layout.method(update) is None:
            return fallback
        # hold_argument retained the receiver before evaluating arguments.
        # Exactly two references must remain, the slot and that temporary.
        # Frozen values carry a high bit and cannot pass this comparison.
        let count = self.output(`load i64, ptr {held}`)
        let unique = self.output(`icmp eq i64 {count}, 2`)
        let current = self.output(`load ptr, ptr {self.replacing_address}`)
        let same = self.output(`icmp eq ptr {current}, {held}`)
        let table = self.object_vtable(held)
        let exact = self.output(`icmp eq ptr {table}, {class_symbol(name, 'vtable')}`)
        let still_held = self.output(`and i1 {unique}, {same}`)
        let allowed = self.output(`and i1 {still_held}, {exact}`)
        let method = class_symbol(name, `method.{update}`)
        return self.output(`select i1 {allowed}, ptr {method}, ptr {fallback}`)
