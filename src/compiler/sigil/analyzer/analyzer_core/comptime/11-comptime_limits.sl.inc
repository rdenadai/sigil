    # Match the native result reader on the supported 64-bit ABI. A
    # collection owns the inline storage of its elements. Strings and
    # nonempty enum variants have additional storage behind their pointers.
    fn constant_storage(self, kind: string) -> tuple[int64, int64]:
        let storage = refinement_storage(kind)
        if storage in ['bool', 'int8', 'byte']:
            return (int64(1), int64(1))
        if storage in ['int32', 'float32', 'char']:
            return (int64(4), int64(4))
        let family = self.records.base(kind)
        if family == 'tuple':
            return self.constant_struct(self.records.arguments(kind))
        if family == 'Option':
            return self.constant_struct(['bool', self.records.arguments(kind).get(0)])
        let layout = self.records.get(kind)
        if layout is RecordLayout and self.records.enum_type(kind) is None:
            let bindings = self.records.bindings(layout, kind)
            let fields: list[string] = []
            for field in layout.fields:
                fields.append(self.records.substitute(field.kind, bindings))
            return self.constant_struct(fields)
        return (int64(8), int64(8))

    fn constant_struct(self, fields: list[string]) -> tuple[int64, int64]:
        let size: int64 = 0
        let alignment: int64 = 1
        for field in fields:
            let (width, boundary) = self.constant_storage(field)
            alignment := max(alignment, boundary)
            size := ((size + boundary - 1) // boundary) * boundary + width
            if size > 1048576:
                break
        return (((size + alignment - 1) // alignment) * alignment, alignment)

    fn constant_payload(self, part: ConstantValue, family: string) -> int64:
        if part.kind == 'string':
            return encoding.utf8(part.text).len()
        if part.items.len() == 0:
            return 0
        if family in ['array', 'list', 'set', 'tuple...', 'map']:
            let types = self.records.arguments(part.kind)
            let (width, _) = self.constant_storage(types.get(0))
            if family == 'map':
                let (other, _) = self.constant_storage(types.get(1))
                return (part.items.len() // 2) * (max(int64(1), width) + max(int64(1), other))
            return part.items.len() * max(int64(1), width)
        if self.records.enum_type(part.kind) is EnumLayout:
            let fields: list[string] = []
            for child in part.items:
                fields.append(child.kind)
            let (width, _) = self.constant_struct(fields)
            return 24 + width
        return 0

    # Charge shared values at each occurrence. Visit children in storage
    # order, without allocating a second list as wide as the input.
    fn check_constant_size(self, token: Token, part: ConstantValue, depth: int64, remaining: int64) -> int64:
        let kind = refinement_storage(part.kind)
        if integer_type(kind) or floating_type(kind) or kind in ['bool', 'char', 'none']:
            return remaining
        if depth > 64:
            self.error(token, 'E0409', 'the value has more than 64 values inside each other')
            return -1
        let family = self.records.base(part.kind)
        if part.regex_program is not None:
            self.error(token, 'E0407', 'native comptime cannot embed a compiled regex program')
            return -1
        if part.regex_match is not None:
            self.error(token, 'E0407', 'native comptime cannot embed a regex match')
            return -1
        if family == 'Result':
            self.error(token, 'E0407', 'native comptime cannot embed a Result inside this value yet')
            return -1
        if self.records.class_layouts.get(family) is ClassLayout:
            self.error(token, 'E0407', 'native comptime cannot embed a class inside this value yet')
            return -1
        let left = remaining - self.constant_payload(part, family)
        if left < 0:
            self.error(token, 'E0409', 'the value is larger than 1 MiB')
            return -1
        for child in part.items:
            left := self.check_constant_size(token, child, depth + 1, left)
            if left < 0:
                return -1
        return left
