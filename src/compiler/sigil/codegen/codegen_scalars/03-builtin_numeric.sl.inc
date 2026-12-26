    fn provided_compare(self, receiver: Operand, member: Node) -> Result[Operand, CodegenError]:
        if member.children.len() != 1:
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let left = self.hold_argument(receiver)
        let right = try self.single_member_argument(receiver.kind, member.children.get(0))
        let order = try self.derived_order(left, right, member)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'int32', value: order })

    fn provided_equals(self, receiver: Operand, member: Node) -> Result[Operand, CodegenError]:
        if member.children.len() != 1:
            return Err(unsupported(member))
        let start = self.managed_slots.len()
        let left = self.hold_argument(receiver)
        let right = try self.single_member_argument(receiver.kind, member.children.get(0))
        let value = self.equal_values(left.kind, left.value, right.value)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'bool', value: value })

    fn single_member_argument(self, kind: string, argument: Node) -> Result[Operand, CodegenError]:
        let other = Operand { kind: '', value: '' }
        if argument.kind == 'SpreadExpression':
            let spread = self.hold_argument(try self.expression(argument.children.get(0)))
            let parts = tuple_parts(spread.kind)
            if parts.len() != 1:
                return Err(unsupported(argument))
            let value = self.output(`extractvalue {self.layouts.llvm_type(spread.kind)} {spread.value}, 0`)
            other := Operand { kind: parts.get(0), value: value }
        else:
            other := try self.expression(collection_argument(argument))
        return Ok(self.hold_argument(try self.convert(other, kind, argument)))

    fn numeric_builtin(self, node: Node) -> Result[Operand, CodegenError]:
        let nodes: list[Node] = []
        for child in node.children:
            if child.kind == 'SpreadExpression' and child.children.get(0).kind == 'TupleLiteral':
                for item in child.children.get(0).children:
                    nodes.append(item)
            else:
                nodes.append(child)
        let kind = self.node_kind(node)
        let ty = self.layouts.llvm_type(kind)
        let name = node.value
        let count: int64 = name == 'abs' ? 1 : 2
        if nodes.len() != count or name == 'abs' and not scalar(kind):
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let values: list[string] = []
        for child in nodes:
            let argument = try self.convert(try self.expression(child), kind, child)
            values.append(self.hold_argument(argument).value)
        let left = values.get(0)
        if name == 'abs':
            let value = try self.absolute_value(node, kind, left)
            return Ok(Operand { kind: kind, value: value })
        let right = values.get(1)
        let take_min = name == 'min'
        if floating(kind):
            let suffix = kind == 'float32' ? 'f32' : 'f64'
            let operation = take_min ? 'minnum' : 'maxnum'
            let callee = `llvm.{operation}.{suffix}`
            self.native_declarations.set(callee, `declare {ty} @{callee}({ty}, {ty})`)
            let value = self.output(`call {ty} @{callee}({ty} {left}, {ty} {right})`)
            return Ok(Operand { kind: kind, value: value })
        let first = ''
        if kind == 'string' or not scalar(kind):
            let order = try self.derived_order(Operand { kind: kind, value: left }, Operand { kind: kind, value: right }, node)
            let predicate = take_min ? 'sle' : 'sge'
            first := self.output(`icmp {predicate} i32 {order}, 0`)
        else:
            let predicate = take_min ? 'lt' : 'gt'
            let sign = signed(kind) ? 's' : 'u'
            first := self.output(`icmp {sign}{predicate} {ty} {left}, {right}`)
        let selected = self.output(`select i1 {first}, {ty} {left}, {ty} {right}`)
        let value = self.retain(Operand { kind: kind, value: selected })
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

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
        self.guard(limited, '.abs_overflow', node.token)
        let callee = `llvm.abs.{ty}`
        self.native_declarations.set(callee, `declare {ty} @{callee}({ty}, i1 immarg)`)
        return Ok(self.output(`call {ty} @{callee}({ty} {value}, i1 false)`))
