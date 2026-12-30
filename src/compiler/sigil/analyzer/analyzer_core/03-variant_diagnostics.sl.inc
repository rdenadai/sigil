    fn variant_names(self, enumeration: EnumLayout) -> string:
        return ''.join(['Variants are ', ', '.join(enumeration.variants)])

    fn variant_construction(self, layout: RecordLayout) -> string:
        if layout.fields.len() == 0:
            return ''.join(['Write `', layout.source_name, '` alone'])
        let fields: list[string] = []
        for field in layout.fields:
            fields.append(''.join([field.name, ': ...']))
        return ''.join(['Write `', layout.source_name, ' { ', ', '.join(fields), ' }`'])

    fn enum_construction(self, enumeration: EnumLayout) -> string:
        for name in enumeration.variants:
            let layout = self.records.get(enumeration.records.get(name, ''))
            if layout is RecordLayout and layout.fields.len() > 0:
                return self.variant_construction(layout)
        return ''

    fn unknown_variant_field(self, token: Token, layout: RecordLayout, name: string, message: string) -> None:
        self.error(token, 'E0308', message,
                   note=`Variant '{layout.source_name}' does not declare a field named '{name}'`,
                   help=`Use one of the variant's declared fields`)

    fn missing_variant_example(self, enumeration: EnumLayout, name: string) -> string:
        let layout = self.records.get(enumeration.records.get(name, ''))
        if layout is not RecordLayout or layout.fields.len() == 0:
            return name
        let fields: list[string] = []
        for field in layout.fields:
            fields.append(field.name)
        return ''.join([name, ' { ', ', '.join(fields), ' }'])

    # Match the longest contiguous block first, then its two disjoint
    # sides, as in the reference analyzer's get_close_matches.
    fn variant_matches(self, left: string, right: string) -> int64:
        if left == '' or right == '':
            return 0
        let start: int64 = 0
        let other: int64 = 0
        let width: int64 = 0
        for i in 0..left.len():
            for j in 0..right.len():
                let size: int64 = 0
                loop i + size < left.len() and j + size < right.len():
                    if left.slice(i + size, i + size + 1) != right.slice(j + size, j + size + 1):
                        break
                    size++
                if size > width:
                    start := i
                    other := j
                    width := size
        if width == 0:
            return 0
        let before = self.variant_matches(left.slice(0, start), right.slice(0, other))
        return width + before + self.variant_matches(left.slice(start + width, left.len()), right.slice(other + width, right.len()))

    fn variant_spelling(self, bindings: list[PatternBinding], fallback: string) -> string:
        for binding in bindings:
            let name = binding.name.lower()
            if name.len() > 64:
                continue
            let members = self.records.base(binding.kind) in ['Union', 'Option'] ? self.union_members(binding.kind) : [binding.kind]
            let best = ''
            let hits: int64 = 0
            let length: int64 = 1
            for member in members:
                let owner = self.records.enum_type(member)
                if owner is not EnumLayout:
                    continue
                for variant in owner.variants:
                    let candidate = variant.lower()
                    let total = candidate.len() + name.len()
                    if candidate.len() > 64 or total == 0:
                        continue
                    let score = self.variant_matches(candidate, name)
                    if score * 10 < total * 3:
                        continue
                    if score * length > hits * total or score * length == hits * total and candidate > best.lower():
                        best := variant
                        hits := score
                        length := total
            if best != '':
                return ''.join(['`', binding.name, '` is not a variant, so it names every value: did you mean `', best, '`?'])
        return fallback
