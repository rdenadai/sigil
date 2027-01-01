    fn provided_compare(self, receiver: Operand, member: Node) -> Result[Operand, CodegenError]:
        if junction_kind(self.node_kind(member)):
            let start = self.managed_slots.len()
            let held = self.hold_argument(receiver)
            let argument = try self.expression(collection_argument(member.children.get(0)))
            let mapped = try self.distribute_binary(member, self.node_kind(member), held, argument)
            self.release_temporaries(start)
            return Ok(mapped)
        let start = self.managed_slots.len()
        let left = self.hold_argument(receiver)
        let operands = try self.provided_operands(receiver.kind, member, 1)
        let right = operands.get(0)
        let order = try self.derived_order(left, right, member)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'int32', value: order })

    fn provided_equals(self, receiver: Operand, member: Node) -> Result[Operand, CodegenError]:
        if junction_kind(self.node_kind(member)):
            let start = self.managed_slots.len()
            let held = self.hold_argument(receiver)
            let argument = try self.expression(collection_argument(member.children.get(0)))
            let mapped = try self.distribute_binary(member, self.node_kind(member), held, argument)
            self.release_temporaries(start)
            return Ok(mapped)
        let start = self.managed_slots.len()
        let left = self.hold_argument(receiver)
        let operands = try self.provided_operands(receiver.kind, member, 1)
        let right = operands.get(0)
        let value = self.equal_values(left.kind, left.value, right.value)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'bool', value: value })

    fn provided_operands(self, kind: string, member: Node, count: int64) -> Result[list[Operand], CodegenError]:
        let sources: list[Node] = []
        for child in member.children:
            sources.append(collection_argument(child))
        let expanded = try self.builtin_operands(Node(member.kind, member.value, member.token, sources))
        if expanded.len() != count:
            return Err(unsupported(member))
        let values: list[Operand] = []
        for argument in expanded:
            values.append(self.hold_argument(try self.convert(argument, kind, member)))
        return Ok(values)

    fn numeric_builtin(self, node: Node) -> Result[Operand, CodegenError]:
        let kind = self.node_kind(node)
        let ty = self.layouts.llvm_type(kind)
        let name = node.value
        let count: int64 = name == 'abs' ? 1 : 2
        let start = self.managed_slots.len()
        let operands = try self.builtin_operands(node)
        if operands.len() != count or name == 'abs' and not scalar(kind):
            return Err(unsupported(node))
        let values: list[string] = []
        for operand in operands:
            let argument = try self.convert(operand, kind, node)
            values.append(self.hold_argument(argument).value)
        let left = values.get(0)
        if name == 'abs':
            let value = try self.absolute_value(node, kind, left)
            self.release_temporaries(start)
            return Ok(Operand { kind: kind, value: value })
        let right = values.get(1)
        let selected = try self.preferred(node, kind, left, right, name == 'min')
        if floating(kind):
            self.release_temporaries(start)
            return Ok(Operand { kind: kind, value: selected })
        let value = self.retain(Operand { kind: kind, value: selected })
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    # The smaller or larger of two values: the first when they have the same place.
    fn preferred(self, node: Node, kind: string, left: string, right: string, take_min: bool) -> Result[string, CodegenError]:
        let ty = self.layouts.llvm_type(kind)
        if floating(kind):
            let suffix = kind == 'float32' ? 'f32' : 'f64'
            let operation = take_min ? 'minnum' : 'maxnum'
            let callee = `llvm.{operation}.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty}, {ty})`)
            return Ok(self.output(`call {ty} @{callee}({ty} {left}, {ty} {right})`))
        let first = ''
        if kind == 'string' or not scalar(kind):
            let order = try self.derived_order(Operand { kind: kind, value: left }, Operand { kind: kind, value: right }, node)
            let predicate = take_min ? 'sle' : 'sge'
            first := self.output(`icmp {predicate} i32 {order}, 0`)
        else:
            let predicate = take_min ? 'le' : 'ge'
            let sign = signed(kind) ? 's' : 'u'
            first := self.output(`icmp {sign}{predicate} {ty} {left}, {right}`)
        return Ok(self.output(`select i1 {first}, {ty} {left}, {ty} {right}`))

    fn absolute_value(self, node: Node, kind: string, value: string) -> Result[string, CodegenError]:
        if kind == 'byte':
            return Ok(value)
        let ty = self.layouts.llvm_type(kind)
        if floating(kind):
            let suffix = kind == 'float32' ? 'f32' : 'f64'
            let callee = `llvm.fabs.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty})`)
            return Ok(self.output(`call {ty} @{callee}({ty} {value})`))
        if not signed(kind):
            return Err(unsupported(node))
        let minimum = match kind:
            'int8' => '-128'
            'int32' => '-2147483648'
            _ => '-9223372036854775808'
        let limited = self.output(`icmp eq {ty} {value}, {minimum}`)
        if self.substitutions.len() != 0 or not self.proven_site(node.token, kind, 'abs'):
            self.guard(limited, '.abs_overflow', node.token)
        let callee = `llvm.abs.{ty}`
        self.native_declarations.set(callee, `declare {ty} @{callee}({ty}, i1 immarg)`)
        return Ok(self.output(`call {ty} @{callee}({ty} {value}, i1 false)`))
