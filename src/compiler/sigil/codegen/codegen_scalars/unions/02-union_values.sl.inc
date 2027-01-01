    fn union_kind(self, kind: string) -> string:
        if kind.starts_with('Union['):
            return kind
        let payload = option_part(kind)
        if payload.starts_with('Union['):
            return payload
        return ''

    fn union_member_index(self, parts: list[string], kind: string) -> int64:
        for index in 0..parts.len():
            if parts.get(index) == kind:
                return index
        return -1

    fn union_tag(self, value: Operand) -> string:
        return self.output(`extractvalue {self.layouts.llvm_type(value.kind)} {value.value}, 0`)

    fn tagged_member(self, value: Operand, kind: string, index: int64) -> Operand:
        let field = self.output(`extractvalue {self.layouts.llvm_type(value.kind)} {value.value}, {index + 1}`)
        return Operand { kind: kind, value: field, owned: value.owned }

    fn union_matches(self, value: Operand, selected: string) -> string:
        let inner = self.union_kind(value.kind)
        let optional = inner != value.kind
        let active = optional ? self.union_tag(value) : 'true'
        let variant = optional ? self.tagged_member(value, inner, 0) : value
        let parts = union_parts(inner)
        let tag = self.union_tag(variant)
        let members = selected.starts_with('Union[') ? union_parts(selected) : [selected]
        let found = 'false'
        for kind in members:
            let index = self.union_member_index(parts, kind)
            if index >= 0:
                let matches = self.output(`icmp eq i32 {tag}, {index}`)
                found := found == 'false' ? matches : self.output(`or i1 {found}, {matches}`)
        return optional ? self.output(`and i1 {active}, {found}`) : found

    fn pack_union(self, target: string, member: Operand, index: int64) -> Operand:
        let ty = self.layouts.llvm_type(target)
        let kind = self.layouts.payload_type(member.kind)
        let payload = member.kind == 'none' ? '0' : member.value
        let tagged = self.output(`insertvalue {ty} zeroinitializer, i32 {index}, 0`)
        let value = self.output(`insertvalue {ty} {tagged}, {kind} {payload}, {index + 1}`)
        return Operand { kind: target, value: value, owned: member.owned }

    # Retag the same payloads when flow analysis restricts the set of possible members.
    fn retag_union(self, value: Operand, target: string) -> Operand:
        let source = union_parts(value.kind)
        let destination = union_parts(target)
        let ty = self.layouts.llvm_type(target)
        let tag = self.union_tag(value)
        let new_tag = '0'
        let output = 'zeroinitializer'
        for index in 0..destination.len():
            let kind = destination.get(index)
            let original = self.union_member_index(source, kind)
            if original >= 0:
                let field = self.tagged_member(value, kind, original)
                output := self.output(`insertvalue {ty} {output}, {self.layouts.payload_type(kind)} {field.value}, {index + 1}`)
                if index != 0:
                    let active = self.output(`icmp eq i32 {tag}, {original}`)
                    new_tag := self.output(`select i1 {active}, i32 {index}, i32 {new_tag}`)
        let tagged = self.output(`insertvalue {ty} {output}, i32 {new_tag}, 0`)
        return Operand { kind: target, value: tagged, owned: value.owned }

    fn union_payload(self, value: Operand, target: string) -> Operand:
        if target == '' or value.kind == target:
            return value
        let inner = self.union_kind(value.kind)
        if inner == '':
            return value
        let variant = inner == value.kind ? value : self.tagged_member(value, inner, 0)
        if target == inner:
            return variant
        if target == 'none' and inner != value.kind:
            return Operand { kind: 'none', value: '0' }
        let index = self.union_member_index(union_parts(inner), target)
        if index >= 0:
            return self.tagged_member(variant, target, index)
        if target.starts_with('Union['):
            return self.retag_union(variant, target)
        let part = option_part(target)
        if inner != value.kind and part != '':
            let narrowed = self.union_payload(variant, part)
            let outer = self.layouts.llvm_type(target)
            let tagged = self.output(`insertvalue {outer} zeroinitializer, i1 {self.union_tag(value)}, 0`)
            let packed = self.output(`insertvalue {outer} {tagged}, {self.layouts.payload_type(narrowed.kind)} {narrowed.value}, 1`)
            return Operand { kind: target, value: packed, owned: value.owned }
        return value

    fn inject_union(self, value: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        let parts = union_parts(target)
        let index = self.union_member_index(parts, value.kind)
        if index < 0:
            for candidate in ['int32', 'int64', 'float32', 'float64']:
                if parts.contains(candidate) and compatible(candidate, value.kind):
                    index := self.union_member_index(parts, candidate)
                    break
        if index < 0:
            for child in 0..parts.len():
                if self.unit.analysis.records.accepts(parts.get(child), value.kind):
                    index := child
                    break
        if index < 0:
            let structural = self.unit.analysis.records.union_storage_member(value.kind, target)
            index := self.union_member_index(parts, structural)
        if index < 0:
            return Err(unsupported(node))
        return Ok(self.pack_union(target, try self.convert(value, parts.get(index), node), index))

    fn union_switch(self, value: Operand, parts: list[string], label: string, fallback: string) -> None:
        let cases: list[string] = []
        for index in 0..parts.len():
            cases.append(`i32 {index}, label %union_member{label}.{index}`)
        self.lines.append(`    switch i32 {self.union_tag(value)}, label %{fallback} [{' '.join(cases)}]`)

    fn convert_union(self, value: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        let source = union_parts(value.kind)
        let destination = union_parts(target)
        if destination.len() != 0:
            let subset = true
            for member in source:
                if not destination.contains(member):
                    subset := false
                    break
            if subset:
                return Ok(self.retag_union(value, target))
        let label = self.next_label()
        self.union_switch(value, source, label, `union_invalid{label}`)
        self.lines.append(`union_invalid{label}:`)
        self.lines.append('    unreachable')
        let incoming: list[string] = []
        for index in 0..source.len():
            self.lines.append(`union_member{label}.{index}:`)
            let field = self.tagged_member(value, source.get(index), index)
            let mapped = try self.convert(field, target, node)
            let retained = self.retain(mapped)
            self.lines.append(`    br label %union_converted{label}.{index}`)
            self.lines.append(`union_converted{label}.{index}:`)
            self.lines.append(`    br label %union_join{label}`)
            incoming.append(`[ {retained}, %union_converted{label}.{index} ]`)
        self.lines.append(`union_join{label}:`)
        let tag = self.output(`phi {self.layouts.llvm_type(target)} {', '.join(incoming)}`)
        return Ok(Operand { kind: target, value: tag, owned: self.needs_storage(target) })

    fn equal_unions(self, kind: string, left: string, right: string, content: bool) -> string:
        let parts = union_parts(kind)
        let a = Operand { kind: kind, value: left }
        let b = Operand { kind: kind, value: right }
        let a_tag = self.union_tag(a)
        let b_tag = self.union_tag(b)
        let same = self.output(`icmp eq i32 {a_tag}, {b_tag}`)
        let label = self.next_label()
        self.lines.append(`    br i1 {same}, label %union_equal{label}, label %union_different{label}`)
        self.lines.append(`union_equal{label}:`)
        self.union_switch(a, parts, label, `union_different{label}`)
        let incoming = [`[ false, %union_different{label} ]`]
        for index in 0..parts.len():
            self.lines.append(`union_member{label}.{index}:`)
            let part = parts.get(index)
            let lhs = self.tagged_member(a, part, index)
            let rhs = self.tagged_member(b, part, index)
            let equal = self.equal_values(part, lhs.value, rhs.value, content)
            self.lines.append(`    br label %union_equal_done{label}.{index}`)
            self.lines.append(`union_equal_done{label}.{index}:`)
            self.lines.append(`    br label %union_equal_join{label}`)
            incoming.append(`[ {equal}, %union_equal_done{label}.{index} ]`)
        self.lines.append(`union_different{label}:`)
        self.lines.append(`    br label %union_equal_join{label}`)
        self.lines.append(`union_equal_join{label}:`)
        return self.output(`phi i1 {', '.join(incoming)}`)

    fn hash_union(self, kind: string, value: string) -> string:
        let parts = union_parts(kind)
        let subject = Operand { kind: kind, value: value }
        let label = self.next_label()
        self.union_switch(subject, parts, label, `union_hash_default{label}`)
        self.lines.append(`union_hash_default{label}:`)
        self.lines.append(`    br label %union_hash_join{label}`)
        let incoming = [`[ 0, %union_hash_default{label} ]`]
        for index in 0..parts.len():
            self.lines.append(`union_member{label}.{index}:`)
            let member = self.tagged_member(subject, parts.get(index), index)
            let hash = self.hash_value(member.kind, member.value)
            let tagged = self.output(`xor i64 {hash}, {index}`)
            self.lines.append(`    br label %union_hashed{label}.{index}`)
            self.lines.append(`union_hashed{label}.{index}:`)
            self.lines.append(`    br label %union_hash_join{label}`)
            incoming.append(`[ {tagged}, %union_hashed{label}.{index} ]`)
        self.lines.append(`union_hash_join{label}:`)
        return self.output(`phi i64 {', '.join(incoming)}`)
