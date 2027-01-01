    fn membership(self, node: Node) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let kind = self.node_kind(rhs)
        if junction_kind(self.node_kind(node)):
            return self.junction_binary(node, self.node_kind(node))
        let annotation = self.kinds.get(key(node.kind, node.token, node.value))
        let found = ''
        if annotation is Annotation and annotation.reference_module == '@tuple-membership':
            found := try self.tuple_contains(lhs, rhs, annotation.reference_name.split(','))
        else if annotation is Annotation and (annotation.reference_module == '@class-membership' or
            annotation.reference_module == '@bound-membership' and self.layouts.object_layout(kind) is LoweredClass):
            found := try self.class_contains(lhs, rhs, kind)
        else if self.layouts.protocol_layout(kind) is LoweredProtocol:
            found := try self.protocol_contains(lhs, rhs, kind)
        else if kind.starts_with('range['):
            let item = try self.range_number(lhs)
            found := self.range_contains(try self.range_source(rhs), item)
        else:
            let family = self.layouts.reference_family(kind)
            let element = match family:
                'string' => 'string'
                'list' => list_element(kind)
                'tuple' => variadic_tuple_element(kind)
                'array' => array_parts(kind).get(0)
                'set' => set_element(kind)
                'map' => map_parts(kind).get(0)
                _ => ''
            if element == '':
                return Err(unsupported(node))
            let start = self.managed_slots.len()
            let item = self.hold_argument(try self.convert(try self.expression(lhs), refinement_storage(element), lhs))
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

    fn protocol_contains(self, needle: Node, container: Node, kind: string) -> Result[string, CodegenError]:
        let layout = self.layouts.protocol_layout(kind)
        if layout is not LoweredProtocol:
            return Err(unsupported(container))
        let method = layout.source.methods.get('contains')
        let index = layout.slot('contains')
        if method is not ClassMethod or index < 0:
            return Err(unsupported(container))
        # The left operand must run before the receiver, even though the
        # indirect call passes the receiver first.
        let start = self.managed_slots.len()
        let wanted = method.signature.parameter_types.get(0)
        let item = self.hold_argument(try self.convert(try self.expression(needle), wanted, needle))
        let receiver = self.hold_argument(try self.expression(container))
        let target = self.protocol_slot(self.protocol_part(receiver, 1), index)
        let found = self.object_invoke(target, 'bool', [item], self.protocol_part(receiver, 0))
        self.release_temporaries(start)
        return Ok(found.value)

    fn class_contains(self, needle: Node, container: Node, kind: string) -> Result[string, CodegenError]:
        let layout = self.layouts.object_layout(kind)
        if layout is not LoweredClass:
            return Err(unsupported(container))
        let method = layout.method('contains')
        let slot = layout.method_slot('contains')
        if method is not ClassMethod or slot < 0:
            return Err(unsupported(container))
        let wanted = method.signature.parameter_types.get(0)
        let start = self.managed_slots.len()
        let item = self.hold_argument(try self.convert(try self.expression(needle), wanted, needle))
        let receiver = self.hold_argument(try self.expression(container))
        let target = self.object_dispatch(receiver.value, slot, 'contains')
        let result = self.object_invoke(target, 'bool', [item], receiver.value)
        self.release_temporaries(start)
        return Ok(result.value)

    fn tuple_contains(self, lhs: Node, rhs: Node, positions: list[string]) -> Result[string, CodegenError]:
        let start = self.managed_slots.len()
        let needle = self.hold_argument(try self.expression(lhs))
        let container = try self.expression(rhs)
        let fields = tuple_parts(container.kind)
        let ty = self.layouts.llvm_type(container.kind)
        let destination = self.entry_slot('i1')
        let label = self.next_label()
        for position in positions:
            let field = fields.get(int64(position))
            let item = try self.convert(needle, refinement_storage(field), lhs)
            let stored = self.output(`extractvalue {ty} {container.value}, {position}`)
            let present = self.equal_values(field, item.value, stored)
            self.release(item)
            self.lines.append(`    store i1 {present}, ptr {destination}`)
            let next = self.next_label()
            self.lines.append(`    br i1 {present}, label %tuple_found{label}, label %tuple_next{next}`)
            self.lines.append(`tuple_next{next}:`)
        self.lines.append(`    br label %tuple_found{label}`)
        self.lines.append(`tuple_found{label}:`)
        self.release(container)
        self.release_temporaries(start)
        return Ok(self.output(`load i1, ptr {destination}`))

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
        let nonzero = self.output(`icmp ne i64 {stride}, 0`)
        let safe_stride = self.output(`select i1 {nonzero}, i64 {stride}, i64 1`)
        let offset = self.output(`urem i64 {distance}, {safe_stride}`)
        let aligned = self.output(`icmp eq i64 {offset}, 0`)
        let valid = self.output(`and i1 {within}, {nonzero}`)
        return self.output(`and i1 {valid}, {aligned}`)
