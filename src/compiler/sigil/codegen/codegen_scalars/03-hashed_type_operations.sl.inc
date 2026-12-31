    fn provided_hash(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        if not callable_kind(operand.kind) and not self.layouts.hashable(operand.kind):
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let held = self.hold_argument(operand)
        let value = self.hash_value(held.kind, held.value)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'int64', value: value })

    fn hash_enum(self, value: string) -> string:
        let present = self.output(`icmp ne ptr {value}, null`)
        let label = self.next_label()
        self.lines.append(`    br i1 {present}, label %hash_present{label}, label %hash_absent{label}`)
        self.lines.append(`hash_absent{label}:`)
        self.lines.append(`    br label %hash_ready{label}`)
        self.lines.append(`hash_present{label}:`)
        let hashed = self.output(`call i64 @sigil_enum_hash(ptr {value})`)
        self.lines.append(`    br label %hash_ready{label}`)
        self.lines.append(`hash_ready{label}:`)
        return self.output(`phi i64 [ 0, %hash_absent{label} ], [ {hashed}, %hash_present{label} ]`)

    fn hash_sum(self, kind: string, value: string, parts: list[string]) -> string:
        let ty = self.layouts.llvm_type(kind)
        let tag_type = parts.len() == 1 ? 'i1' : 'i8'
        let tag = self.output(`extractvalue {ty} {value}, 0`)
        let present = parts.len() == 1 ? tag : self.output(`icmp eq i8 {tag}, 1`)
        let label = self.next_label()
        self.lines.append(`    br i1 {present}, label %hash_payload{label}, label %hash_other{label}`)
        self.lines.append(`hash_payload{label}:`)
        let payload = self.hash_field(ty, value, parts.get(0), 1)
        self.lines.append(`    br label %hash_payload_done{label}`)
        self.lines.append(`hash_payload_done{label}:`)
        self.lines.append(`    br label %hash_sum_done{label}`)
        self.lines.append(`hash_other{label}:`)
        let other = parts.len() == 1 ? '0' : self.hash_field(ty, value, parts.get(1), 2)
        self.lines.append(`    br label %hash_other_done{label}`)
        self.lines.append(`hash_other_done{label}:`)
        self.lines.append(`    br label %hash_sum_done{label}`)
        self.lines.append(`hash_sum_done{label}:`)
        let hash = self.output(`phi i64 [ {payload}, %hash_payload_done{label} ], [ {other}, %hash_other_done{label} ]`)
        let widened = self.output(`zext {tag_type} {tag} to i64`)
        return self.output(`xor i64 {hash}, {widened}`)

    fn hash_field(self, ty: string, value: string, kind: string, index: int64) -> string:
        if kind == 'none':
            return '0'
        let field = self.output(`extractvalue {ty} {value}, {index}`)
        return self.hash_value(kind, field)

    fn hash_value(self, kind: string, value: string) -> string:
        if callable_kind(kind):
            # The two pointers that equality compares.
            let target = self.output(`extractvalue {CALLABLE_VALUE} {value}, 0`)
            let environment = self.output(`extractvalue {CALLABLE_VALUE} {value}, 1`)
            let first = self.output(`ptrtoint ptr {target} to i64`)
            let second = self.output(`ptrtoint ptr {environment} to i64`)
            return self.output(`call i64 @sigil_hash_field(i64 {first}, i64 {second})`)
        if kind == 'complex':
            let real = self.hash_field(COMPLEX_VALUE, value, 'float64', 0)
            let imag = self.hash_field(COMPLEX_VALUE, value, 'float64', 1)
            let first = self.output(`call i64 @sigil_hash_field(i64 0, i64 {real})`)
            return self.output(`call i64 @sigil_hash_field(i64 {first}, i64 {imag})`)
        if kind.starts_with('.refined.'):
            return self.hash_value(refinement_storage(kind), value)
        if self.layouts.protocol_layout(kind) is LoweredProtocol:
            return self.output(`call i64 @.sigil.protocol.hash({PROTOCOL_VALUE} {value})`)
        let family = self.layouts.reference_family(kind)
        if family == 'string':
            return self.output(`call i64 @sigil_string_hash(ptr {value})`)
        if family == 'class':
            return self.output(`call i64 @.sigil.class.hash(ptr {value})`)
        if family == 'enum':
            return self.hash_enum(value)
        if family == 'range':
            let suffix = kind == 'range[int64]' ? '_i64' : ''
            return self.output(`call i64 @sigil_range_hash{suffix}(ptr {value})`)
        if family == 'junction':
            self.native_declarations.set('sigil_junction_hash', 'declare i64 @sigil_junction_hash(ptr)')
            return self.output(`call i64 @sigil_junction_hash(ptr {value})`)
        if family == 'matrix':
            self.native_declarations.set('sigil_matrix_hash', 'declare i64 @sigil_matrix_hash(ptr)')
            return self.output(`call i64 @sigil_matrix_hash(ptr {value})`)
        if family in ['list', 'array', 'map', 'set', 'tuple']:
            return self.output(`call i64 @sigil_{family}_hash(ptr {value})`)
        let ty = self.layouts.llvm_type(kind)
        if floating(kind):
            let bit_type = kind == 'float32' ? 'i32' : 'i64'
            let bits = self.output(`bitcast {ty} {value} to {bit_type}`)
            let widened = kind == 'float32' ? self.output(`zext i32 {bits} to i64`) : bits
            let zero = self.output(`fcmp oeq {ty} {value}, 0.0`)
            return self.output(`select i1 {zero}, i64 0, i64 {widened}`)
        if kind == 'none':
            return '0'
        if scalar(kind):
            return kind == 'int64' ? value : self.output(`zext {ty} {value} to i64`)
        if kind.starts_with('Union['):
            return self.hash_union(kind, value)
        let parts = sum_parts(kind)
        if parts.len() > 0:
            return self.hash_sum(kind, value, parts)
        let record_layout = self.layouts.record_layout(kind)
        let fields = tuple_parts(kind)
        if record_layout is LoweredRecord:
            for field in record_layout.fields:
                fields.append(field.kind)
        let hashed = '1469598103934665603'
        for index in 0..fields.len():
            let field_hash = self.hash_field(ty, value, fields.get(index), index)
            hashed := self.output(`call i64 @sigil_hash_field(i64 {hashed}, i64 {field_hash})`)
        return hashed
