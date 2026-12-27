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
