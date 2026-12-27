    fn test_list_pattern(self, pattern: Node, value: Operand, rejected: string,
                         names: map[string, Operand], rests: Option[list[ListRestBinding]]) -> Result[None, CodegenError]:
        let element = list_element(value.kind)
        if element == '' or rejected == '':
            return Err(unsupported(pattern))
        let count = pattern.children.len()
        let has_tail = count > 0 and pattern.children.get(count - 1).kind == 'RestPattern'
        let prefix = has_tail ? count - 1 : count
        let length = self.list_length(value.value)
        let comparison = has_tail ? 'uge' : 'eq'
        self.require_pattern(self.output(`icmp {comparison} i64 {length}, {prefix}`), rejected)
        if prefix > 0:
            # Bounds are checked above. The subject owns each element until the arm retains its bindings.
            let data_slot = self.output(`getelementptr inbounds %sigil.list, ptr {value.value}, i32 0, i32 7`)
            let data = self.output(`load ptr, ptr {data_slot}`)
            let ty = self.layouts.element_storage_type(element)
            for index in 0..prefix:
                let item = pattern.children.get(index)
                if item.kind != 'WildcardPattern':
                    let slot = self.output(`getelementptr inbounds {ty}, ptr {data}, i64 {index}`)
                    let operand = Operand { kind: element, value: self.load_element(slot, element) }
                    try self.test_pattern(item, operand, rejected, names, rests)
        if has_tail:
            let tail = pattern.children.get(prefix)
            if tail.value != '_':
                if rests is not list[ListRestBinding]:
                    return Err(unsupported(tail))
                rests.append(ListRestBinding { pattern: tail, source: value, prefix: prefix })
        return Ok(None)

    fn copy_pattern_tail(self, binding: ListRestBinding) -> Operand:
        self.native_declarations.set('sigil_list_tail', 'declare ptr @sigil_list_tail(ptr, i64)')
        let copy = self.output(`call ptr @sigil_list_tail(ptr {binding.source.value}, i64 {binding.prefix})`)
        self.guard(self.output(`icmp eq ptr {copy}, null`), '.out_of_memory', binding.pattern.token)
        return Operand { kind: binding.source.kind, value: copy, owned: true }
