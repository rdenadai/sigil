    fn numeric_call_member(self, returned: Operand, selected: string, node: Node) -> Result[Operand, CodegenError]:
        if selected == '' or selected == returned.kind:
            return Ok(returned)
        if returned.kind.starts_with('Union[') and union_parts(returned.kind).contains(selected):
            return Ok(self.union_payload(returned, selected))
        let source = sum_parts(returned.kind)
        let output = sum_parts(selected)
        if source.len() != 2 or output.len() != 2 or source.get(1) != output.get(1) or not union_parts(source.get(0)).contains(output.get(0)):
            return Err(unsupported(node))
        # Both representations keep the inactive Result payload zeroed.
        # Move the selected matrix and the possible error without changing reference counts.
        let tag = self.union_tag(returned)
        let choices = self.tagged_member(returned, source.get(0), 0)
        let success = self.union_payload(choices, output.get(0))
        let failure = self.tagged_member(returned, source.get(1), 1)
        let ty = self.layouts.llvm_type(selected)
        let tagged = self.output(`insertvalue {ty} zeroinitializer, i8 {tag}, 0`)
        let placed = self.output(`insertvalue {ty} {tagged}, {self.layouts.payload_type(success.kind)} {success.value}, 1`)
        let value = self.output(`insertvalue {ty} {placed}, {self.layouts.payload_type(failure.kind)} {failure.value}, 2`)
        return Ok(Operand { kind: selected, value: value, owned: returned.owned })
