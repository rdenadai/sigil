    fn snapshot(self, operand: Operand, freeze: string = 'true') -> string:
        if self.layouts.protocol_layout(operand.kind) is LoweredProtocol:
            let copy = self.output(`call {PROTOCOL_VALUE} @.sigil.protocol.snapshot({PROTOCOL_VALUE} {operand.value}, i1 {freeze})`)
            self.release(operand)
            return copy
        let object_layout = self.layouts.object_layout(operand.kind)
        if object_layout is LoweredClass:
            if self.unit.analysis.records.immutable_collection_contents(operand.kind):
                return self.retain(operand)
            let copy = self.output(`call ptr @.sigil.class.copy(ptr {operand.value}, i1 {freeze})`)
            self.release(operand)
            return copy
        let family = self.layouts.reference_family(operand.kind)
        if family == 'junction':
            self.native_declarations.set('sigil_junction_copy', 'declare ptr @sigil_junction_copy(ptr)')
            let copy = self.output(`call ptr @sigil_junction_copy(ptr {operand.value})`)
            if freeze != 'false':
                self.native_declarations.set('sigil_junction_freeze', 'declare zeroext i8 @sigil_junction_freeze(ptr)')
                if freeze == 'true':
                    self.lines.append(`    call zeroext i8 @sigil_junction_freeze(ptr {copy})`)
                else:
                    let label = self.next_label()
                    self.lines.append(`    br i1 {freeze}, label %junction_freeze{label}, label %junction_copied{label}`)
                    self.lines.append(`junction_freeze{label}:`)
                    self.lines.append(`    call zeroext i8 @sigil_junction_freeze(ptr {copy})`)
                    self.lines.append(`    br label %junction_copied{label}`)
                    self.lines.append(`junction_copied{label}:`)
            self.release(operand)
            return copy
        if family in ['list', 'array', 'map', 'set', 'matrix']:
            if family == 'matrix':
                self.native_declarations.set('sigil_matrix_copy_frozen', 'declare ptr @sigil_matrix_copy_frozen(ptr)')
            let copy = self.output(`call ptr @sigil_{family}_copy_frozen(ptr {operand.value})`)
            let was_present = self.output(`icmp ne ptr {operand.value}, null`)
            let no_copy = self.output(`icmp eq ptr {copy}, null`)
            let failed = self.output(`and i1 {was_present}, {no_copy}`)
            let label = self.next_label()
            self.lines.append(`    br i1 {failed}, label %snapshot_failed{label}, label %snapshot_ready{label}`)
            self.lines.append(`snapshot_failed{label}:`)
            self.lines.append('    call void @sigil_out_of_memory()')
            self.lines.append('    unreachable')
            self.lines.append(`snapshot_ready{label}:`)
            self.release(operand)
            return copy
        let parts = tagged_parts(operand.kind)
        if parts.len() == 0:
            return self.retain(operand)
        # Inactive payloads are zero in the native sum representation.
        let ty = self.layouts.llvm_type(operand.kind)
        let copy = operand.value
        for index in 0..parts.len():
            let kind = parts.get(index)
            if self.needs_storage(kind):
                let field = self.output(`extractvalue {ty} {operand.value}, {index + 1}`)
                let frozen = self.snapshot(Operand { kind: kind, value: field }, freeze)
                copy := self.output(`insertvalue {ty} {copy}, {self.layouts.llvm_type(kind)} {frozen}, {index + 1}`)
        self.release(operand)
        return copy

    fn equal_values(self, kind: string, left: string, right: string, content: bool = false) -> string:
        if kind == 'none':
            return 'true'
        if callable_kind(kind):
            return self.equal_callables(left, right)
        if kind == 'complex':
            return self.equal_complexes(left, right)
        if self.layouts.enum_layout(kind) is EnumLayout:
            return self.equal_enums(left, right)
        if self.layouts.protocol_layout(kind) is LoweredProtocol:
            return self.output(`call i1 @.sigil.protocol.equals({PROTOCOL_VALUE} {left}, {PROTOCOL_VALUE} {right})`)
        let object_layout = self.layouts.object_layout(kind)
        if object_layout is LoweredClass:
            return self.output(`call i1 @.sigil.class.equal(ptr {left}, ptr {right})`)
        let family = self.layouts.reference_family(kind)
        if family == 'range':
            return self.equal_ranges(kind, left, right)
        if family == 'matrix':
            self.native_declarations.set('sigil_matrix_equals', 'declare i8 @sigil_matrix_equals(ptr, ptr)')
            let status = self.output(`call i8 @sigil_matrix_equals(ptr {left}, ptr {right})`)
            return self.output(`icmp ne i8 {status}, 0`)
        if family == 'junction':
            self.native_declarations.set('sigil_junction_equals', 'declare i8 @sigil_junction_equals(ptr, ptr)')
            let status = self.output(`call i8 @sigil_junction_equals(ptr {left}, ptr {right})`)
            return self.output(`icmp ne i8 {status}, 0`)
        if family in ['string', 'list', 'array', 'map', 'set', 'tuple']:
            let operation = `sigil_{family}_equals`
            if content and family != 'string':
                operation := `sigil_{family}_content_equals`
                self.native_declarations.set(operation, `declare i8 @{operation}(ptr, ptr)`)
            let status = self.output(`call i8 @{operation}(ptr {left}, ptr {right})`)
            return self.output(`icmp ne i8 {status}, 0`)
        let ty = self.layouts.llvm_type(kind)
        if floating(kind):
            return self.output(`fcmp oeq {ty} {left}, {right}`)
        if fixed_tuple_kind(kind):
            return self.equal_fields(ty, left, right, tuple_parts(kind), 0, 'true', content)
        if kind.starts_with('Union['):
            return self.equal_unions(kind, left, right, content)
        let parts = sum_parts(kind)
        if parts.len() > 0:
            let tag_type = parts.len() == 1 ? 'i1' : 'i8'
            let a = self.output(`extractvalue {ty} {left}, 0`)
            let b = self.output(`extractvalue {ty} {right}, 0`)
            let same = self.output(`icmp eq {tag_type} {a}, {b}`)
            return self.equal_fields(ty, left, right, parts, 1, same, content)
        let layout = self.layouts.record_layout(kind)
        if layout is LoweredRecord:
            let types: list[string] = []
            for field in layout.fields:
                types.append(field.kind)
            return self.equal_fields(ty, left, right, types, 0, 'true', content)
        return self.output(`icmp eq {ty} {left}, {right}`)

    fn equal_fields(self, ty: string, left: string, right: string, fields: list[string], offset: int64,
                    previous: string, content: bool) -> string:
        let same = previous
        for index in 0..fields.len():
            let kind = fields.get(index)
            if kind != 'none':
                let a = self.output(`extractvalue {ty} {left}, {index + offset}`)
                let b = self.output(`extractvalue {ty} {right}, {index + offset}`)
                let equal = self.equal_values(kind, a, b, content)
                same := self.output(`and i1 {same}, {equal}`)
        return same

    fn emit_element_operations(self, kind: string) -> None:
        let name = element_operations(kind)
        let ty = self.layouts.element_storage_type(kind)
        let size = `ptrtoint (ptr getelementptr ({ty}, ptr null, i64 1) to i64)`
        let alignment = `ptrtoint (ptr getelementptr (\{ i8, {ty} \}, ptr null, i32 0, i32 1) to i64)`
        let managed = self.needs_storage(kind)
        let copy = managed ? `@{name}.copy` : 'null'
        let retain = managed ? `@{name}.retain` : 'null'
        let release = managed ? `@{name}.release` : 'null'
        let copy_owns = managed ? 1 : 0
        let freezes = (self.layouts.object_layout(kind) is LoweredClass or self.layouts.protocol_layout(kind) is LoweredProtocol or
                       junction_kind(kind) or tagged_parts(kind).len() != 0 and managed)
        let freeze_callback = freezes ? `@{name}.freeze` : 'null'
        let hash_callback = self.layouts.hashable(kind, payload=true) ? `@{name}.hash` : 'null'
        # Mutations compare stored contents. Reusing a collection that contains
        # NaN leaves iterators valid even though ordinary equality returns false.
        let family = self.layouts.reference_family(kind)
        let separate = managed and (family in ['list', 'array', 'map', 'set', 'tuple'] or
                        tagged_parts(kind).len() != 0 or fixed_tuple_kind(kind) or self.layouts.record_layout(kind) is LoweredRecord)
        let contents = separate ? `@{name}.contents` : `@{name}.equals`
        self.lines.append(`@{name} = internal constant %sigil.type_ops \{ i64 {size}, i64 {alignment}, i8 {copy_owns}, ptr {copy}, ptr {retain}, ptr {release}, ptr {freeze_callback}, ptr @{name}.equals, ptr {hash_callback}, ptr {contents}, i8 1 \}`)
        if managed:
            self.lines.append(`define internal void @{name}.copy(ptr %target, ptr %source) \{`)
            let loaded = self.load_element('%source', kind)
            self.store_element('%target', kind, self.snapshot(Operand { kind: kind, value: loaded }, 'false'))
            self.lines.append('    ret void')
            self.lines.append('}')
            if freezes:
                self.lines.append(`define internal zeroext i8 @{name}.freeze(ptr %source) \{`)
                let before = Operand { kind: kind, value: self.load_element('%source', kind), owned: true }
                self.store_element('%source', kind, self.snapshot(before))
                self.lines.append('    ret i8 1')
                self.lines.append('}')
            for retaining in [true, false]:
                let operation = retaining ? 'retain' : 'release'
                self.lines.append(`define internal void @{name}.{operation}(ptr %source) \{`)
                let value = self.load_element('%source', kind)
                self.track_value(Operand { kind: kind, value: value }, retaining)
                self.lines.append('    ret void')
                self.lines.append('}')
        for content in [false, true]:
            if content and not separate:
                break
            let callback = content ? contents : `@{name}.equals`
            self.lines.append(`define internal zeroext i8 {callback}(ptr %left, ptr %right) \{`)
            let left = self.load_element('%left', kind)
            let right = self.load_element('%right', kind)
            let same = self.equal_values(kind, left, right, content)
            let status = self.output(`zext i1 {same} to i8`)
            self.lines.append(`    ret i8 {status}`)
            self.lines.append('}')
        if hash_callback != 'null':
            self.lines.append(`define internal i64 @{name}.hash(ptr %source) \{`)
            let result = self.hash_value(kind, self.load_element('%source', kind))
            self.lines.append(`    ret i64 {result}`)
            self.lines.append('}')
