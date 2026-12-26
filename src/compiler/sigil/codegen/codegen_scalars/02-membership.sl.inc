    fn membership(self, node: Node) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let kind = self.node_kind(rhs)
        let found = ''
        if kind.starts_with('range[') and self.inline_range(rhs):
            let item = try self.range_number(lhs)
            found := self.range_contains(try self.range_bounds(rhs), item)
        else:
            let family = self.layouts.reference_family(kind)
            let element = match family:
                'string' => 'string'
                'list' => list_element(kind)
                'array' => array_parts(kind).get(0)
                'set' => set_element(kind)
                'map' => map_parts(kind).get(0)
                _ => ''
            if element == '':
                return Err(unsupported(node))
            let start = self.managed_slots.len()
            let item = self.hold_argument(try self.convert(try self.expression(lhs), element, lhs))
            let container = try self.expression(rhs)
            let needle = item.value
            if family != 'string':
                needle := self.entry_slot(self.layouts.element_storage_type(element))
                self.store_element(needle, element, item.value)
            let present = self.output(`call i8 @sigil_{family}_contains(ptr {container.value}, ptr {needle})`)
            self.release(container)
            self.release_temporaries(start)
            found := self.output(`icmp ne i8 {present}, 0`)
        let value = node.value == 'not in' ? self.output(`xor i1 {found}, true`) : found
        return Ok(Operand { kind: 'bool', value: value })

    fn range_contains(self, bounds: RangeBounds, item: string) -> string:
        let lower = self.output(`icmp sge i64 {item}, {bounds.start}`)
        let upper = self.output(`icmp sle i64 {item}, {bounds.start}`)
        let after_start = self.output(`select i1 {bounds.forward}, i1 {lower}, i1 {upper}`)
        let before_stop = self.range_before_stop(bounds, item)
        let within = self.output(`and i1 {after_start}, {before_stop}`)
        # The unsigned distance can span the entire signed int64 range.
        let distance_up = self.output(`sub i64 {item}, {bounds.start}`)
        let distance_down = self.output(`sub i64 {bounds.start}, {item}`)
        let distance = self.output(`select i1 {bounds.forward}, i64 {distance_up}, i64 {distance_down}`)
        let negative = self.output(`sub i64 0, {bounds.stride}`)
        let stride = self.output(`select i1 {bounds.forward}, i64 {bounds.stride}, i64 {negative}`)
        let offset = self.output(`urem i64 {distance}, {stride}`)
        let aligned = self.output(`icmp eq i64 {offset}, 0`)
        return self.output(`and i1 {within}, {aligned}`)
