    fn record_expression(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let layout = self.layouts.record_layout(kind)
        if layout is not LoweredRecord:
            return Err(unsupported(node))
        let aggregate = 'zeroinitializer'
        let ty = self.layouts.llvm_type(kind)
        let storage = self.hold_temporary(Operand { kind: kind, value: aggregate, owned: true })
        let supplied: set[int64] = {}
        for part in node.children:
            if part.kind == 'SpreadExpression':
                let spread = try self.expression(part.children.get(0))
                if spread.kind != kind:
                    return Err(unsupported(part))
                let copied = self.retain(spread)
                self.release(Operand { kind: kind, value: aggregate, owned: true })
                aggregate := copied
                for index in 0..layout.fields.len():
                    supplied.add(index)
            else:
                let index = layout.field_index(part.value)
                if index < 0 or part.kind != 'NamedArgument':
                    return Err(unsupported(part))
                let child = part.children.get(0)
                let field = layout.fields.get(index).kind
                let value = try self.convert(try self.expression(child), field, child)
                aggregate := self.insert_record_field(ty, aggregate, index, value, supplied.contains(index))
                supplied.add(index)
            self.lines.append(`    store {ty} {aggregate}, ptr {storage}`)
        for index in 0..layout.fields.len():
            if supplied.contains(index):
                continue
            let field = layout.fields.get(index)
            let initializer = layout.defaults.get(field.name)
            if initializer is not Node:
                return Err(unsupported(node))
            let label = `@.sigil.record.default.{encoding.hex(encoding.utf8(kind))}.{index}`
            self.layouts.register_default(DefaultExpression(label, layout.scope, initializer, field.kind))
            let value = self.object_invoke(label, field.kind, [])
            aggregate := self.insert_record_field(ty, aggregate, index, value, false)
            self.lines.append(`    store {ty} {aggregate}, ptr {storage}`)
        let _ = self.managed_slots.pop()
        return Ok(Operand { kind: kind, value: aggregate, owned: true })

    fn insert_record_field(self, ty: string, aggregate: string, index: int64, operand: Operand, replacing: bool) -> string:
        let field_type = self.layouts.llvm_type(operand.kind)
        let value = self.snapshot(operand)
        if replacing and self.needs_storage(operand.kind):
            let previous = self.output(`extractvalue {ty} {aggregate}, {index}`)
            self.release(Operand { kind: operand.kind, value: previous, owned: true })
        return self.output(`insertvalue {ty} {aggregate}, {field_type} {value}, {index}`)
