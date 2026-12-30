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

    # SequenceMatcher compares each candidate against the misspelling.
    # Index the latter once and extend contiguous matches from the previous
    # row. Frequent characters in long names extend a match but do not seed it.
    fn variant_matches(self, left: string, right: string) -> int64:
        let a: list[int64] = []
        let b: list[int64] = []
        let positions: map[int64, list[int64]] = {}
        for letter in left:
            a.append(int64(letter))
        for letter in right:
            let code = int64(letter)
            let indexes = positions.get(code, [])
            indexes.append(b.len())
            positions.set(code, indexes)
            b.append(code)
        let pending: list[tuple[int64, int64, int64, int64]] = [(0, a.len(), 0, b.len())]
        let hits: int64 = 0
        loop pending.len() > 0:
            let (lo, hi, first, last) = pending.get(pending.len() - 1)
            let _ = pending.pop()
            let start = lo
            let other = first
            let width: int64 = 0
            let prior: map[int64, int64] = {}
            for i in lo..hi:
                let row: map[int64, int64] = {}
                let indexes = positions.get(a.get(i), [])
                if b.len() < 200 or indexes.len() <= b.len() // 100 + 1:
                    for j in indexes:
                        if j < first:
                            continue
                        if j >= last:
                            break
                        let size = prior.get(j - 1, 0) + 1
                        row.set(j, size)
                        if size > width:
                            start := i - size + 1
                            other := j - size + 1
                            width := size
                prior := row
            loop start > lo and other > first and a.get(start - 1) == b.get(other - 1):
                start -= 1
                other -= 1
                width += 1
            loop start + width < hi and other + width < last and a.get(start + width) == b.get(other + width):
                width += 1
            if width == 0:
                continue
            hits += width
            if lo < start and first < other:
                pending.append((lo, start, first, other))
            if start + width < hi and other + width < last:
                pending.append((start + width, hi, other + width, last))
        return hits

    fn variant_spelling(self, bindings: list[PatternBinding], fallback: string) -> string:
        for binding in bindings:
            let name = binding.name.lower()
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
                    if total == 0 or candidate.len() * 10 < total * 3 or name.len() * 10 < total * 3:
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
