    fn comptime_operand(self, node: Node, stored: ConstantValue) -> Result[Operand, CodegenError]:
        let kind = stored.kind
        if kind.starts_with('.refined.'):
            let raw = ConstantValue(refinement_storage(kind), stored.number, stored.real, stored.text)
            let value = try self.comptime_operand(node, raw)
            if stored.proven_refinement == kind:
                return Ok(Operand { ...value, kind: kind })
            return self.check_refined_operand(node, kind, value)
        if kind == 'string':
            return Ok(self.literal_text(stored.text))
        if floating(kind):
            let decimal = float_constant(stored.real.to_string())
            let value = kind == 'float32' ? self.output(`fptrunc double {decimal} to float`) : decimal
            return Ok(Operand { kind: kind, value: value })
        if kind == 'bool':
            return Ok(Operand { kind: kind, value: stored.number == 0 ? 'false' : 'true' })
        if kind == 'none' or width(kind) != 0:
            return Ok(Operand { kind: kind, value: stored.number.to_string() })
        if option_part(kind) != '':
            if stored.items.len() == 0:
                return Ok(Operand { kind: kind, value: 'zeroinitializer' })
            let payload = try self.comptime_operand(node, stored.items.get(0))
            return self.present_option(kind, payload, node)
        if kind.starts_with('Union[') and stored.items.len() == 1:
            let payload = try self.comptime_operand(node, stored.items.get(0))
            return self.inject_union(payload, kind, node)
        if stored.variant != '' and stored.fields.len() == 0:
            return Ok(Operand { kind: kind, value: enum_constant(kind, stored.variant) })
        let element = list_element(kind)
        if stored.items.len() != 0 and element in ['int8', 'byte', 'bool', 'int32', 'int64']:
            return Ok(self.comptime_integer_list(node, stored, element))
        let children: list[Node] = []
        for item in stored.items:
            let location = self.next_label().to_string()
            self.comptime_slots.set(location, item)
            children.append(Node('EmbeddedComptime', location, node.token, []))
        if kind.starts_with('map['):
            let pairs: list[Node] = []
            for index in range(0, children.len(), 2):
                pairs.append(Node('MapEntry', '', node.token, [children.get(index), children.get(index + 1)]))
            return self.hashed_literal(Node('MapLiteral', '', node.token, pairs), kind)
        if kind.starts_with('set['):
            return self.hashed_literal(Node('SetLiteral', '', node.token, children), kind)
        if kind.starts_with('list['):
            return self.list_literal(Node('ListLiteral', '', node.token, children), kind)
        if kind.starts_with('array['):
            return self.array_literal(Node('ArrayLiteral', '', node.token, children), kind)
        if variadic_tuple_element(kind) != '':
            return self.variadic_tuple_literal(Node('TupleLiteral', '', node.token, children), kind)
        if kind.starts_with('tuple['):
            return self.tuple_literal(Node('TupleLiteral', '', node.token, children), kind)
        if (stored.fields.len() == children.len() and
            (stored.variant != '' or self.layouts.record_layout(kind) is LoweredRecord)):
            let fields: list[Node] = []
            for index in 0..children.len():
                fields.append(Node('NamedArgument', stored.fields.get(index), node.token, [children.get(index)]))
            let record_node = Node('RecordLiteral', '', node.token, fields)
            return stored.variant == '' ? self.record_expression(record_node, kind) :
                self.enum_record_expression(record_node, kind, stored.variant)
        return Err(unsupported(node))

    # The runtime copies plain integer storage. Emit one constant array instead
    # of a synthetic AST, a stack slot and a checked append for every element.
    fn comptime_integer_list(self, node: Node, stored: ConstantValue, element: string) -> Operand:
        let count = stored.items.len()
        let storage = self.layouts.element_storage_type(element)
        let parts: list[string] = []
        let data = ''
        if storage == 'i8':
            let digits = '0123456789ABCDEF'
            let escapes: list[string] = []
            for high in 0..16:
                for low in 0..16:
                    escapes.append(''.join(['\\', digits.slice(high, high + 1), digits.slice(low, low + 1)]))
            for item in stored.items:
                parts.append(escapes.get(item.number & 255))
            data := ''.join(['c"', ''.join(parts), '"'])
        else:
            for item in stored.items:
                parts.append(`{storage} {item.number}`)
            data := `[{', '.join(parts)}]`
        let label = `@.sigil.comptime.list.{self.native_declarations.len()}`
        self.native_declarations.set(label, `{label} = private unnamed_addr constant [{count} x {storage}] {data}`)
        self.element_types.add(element)
        let pointer = self.output(`call ptr @sigil_list_new(ptr @{element_operations(element)}, ptr {label}, i64 {count})`)
        self.guard(self.output(`icmp eq ptr {pointer}, null`), '.out_of_memory', node.token)
        return Operand { kind: stored.kind, value: pointer, owned: true }
