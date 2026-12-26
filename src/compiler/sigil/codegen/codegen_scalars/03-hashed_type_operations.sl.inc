    fn hash_reference(self, kind: string, value: string, family: string) -> string:
        let present = self.output(`icmp ne ptr {value}, null`)
        let label = self.next_label()
        self.lines.append(`    br i1 {present}, label %hash_present{label}, label %hash_absent{label}`)
        self.lines.append(`hash_absent{label}:`)
        self.lines.append(`    br label %hash_ready{label}`)
        self.lines.append(`hash_present{label}:`)
        let hashed = ''
        if family == 'enum':
            hashed := self.output(`call i64 @sigil_enum_hash(ptr {value})`)
        else:
            let layout = self.layouts.object_layout(kind)
            if layout is LoweredClass and layout.defines_equality():
                let callee = class_symbol(kind, 'method.hash')
                let previous = self.output('call i8 @sigil_hash_leave()')
                hashed := self.output(`call i64 {callee}(ptr {value})`)
                self.lines.append(`    call void @sigil_hash_return(i8 {previous})`)
            else:
                let id_slot = self.output(`getelementptr %sigil.class_header, ptr {value}, i32 0, i32 2`)
                hashed := self.output(`load i64, ptr {id_slot}`)
        self.lines.append(`    br label %hash_ready{label}`)
        self.lines.append(`hash_ready{label}:`)
        return self.output(`phi i64 [ 0, %hash_absent{label} ], [ {hashed}, %hash_present{label} ]`)

    fn hash_fields(self, kind: string, value: string, fields: list[string], offset: int64, seed: string) -> string:
        let hashed = seed
        for index in 0..fields.len():
            let part = fields.get(index)
            if part != 'none':
                let field = self.output(`extractvalue {self.layouts.llvm_type(kind)} {value}, {index + offset}`)
                let field_hash = self.hash_value(part, field)
                hashed := self.output(`call i64 @sigil_hash_field(i64 {hashed}, i64 {field_hash})`)
        return hashed

    fn hash_value(self, kind: string, value: string) -> string:
        let family = self.layouts.reference_family(kind)
        if family == 'string':
            return self.output(`call i64 @sigil_string_hash(ptr {value})`)
        if family in ['class', 'enum']:
            return self.hash_reference(kind, value, family)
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
        let parts = sum_parts(kind)
        let seed = '1469598103934665603'
        if parts.len() > 0:
            let tag = self.output(`extractvalue {ty} {value}, 0`)
            let tag_type = parts.len() == 1 ? 'i1' : 'i8'
            let widened = self.output(`zext {tag_type} {tag} to i64`)
            seed := self.output(`call i64 @sigil_hash_field(i64 {seed}, i64 {widened})`)
            # Sigil zeroes inactive payloads. Reference hashing accepts those nulls.
            return self.hash_fields(kind, value, parts, 1, seed)
        let record_layout = self.layouts.record_layout(kind)
        let fields = tuple_parts(kind)
        if record_layout is LoweredRecord:
            for field in record_layout.fields:
                fields.append(field.kind)
        return self.hash_fields(kind, value, fields, 0, seed)
