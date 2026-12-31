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

    # SEP-061 changed the standard error records. A user-defined record
    # with the same spelling must keep the ordinary unknown-field help.
    compared_error_codes: map[string, string] = {}

    fn remember_error_code(self, expression: Node) -> None:
        let lhs = expression.children.get(0)
        let rhs = expression.children.get(1)
        if (lhs.kind == 'StringLiteral') == (rhs.kind == 'StringLiteral'):
            return
        let quoted_side = lhs.kind == 'StringLiteral' ? lhs : rhs
        let member = lhs.kind == 'StringLiteral' ? rhs : lhs
        loop member.kind == 'ClassMemberAccess' and member.children.len() > 0:
            member := member.children.get(0)
        if member.kind == 'ClassMemberAccess' and member.value == 'code':
            let code = match decode_source_text(quoted_side.value):
                Ok(text) => text
                Err(_) => ''
            self.compared_error_codes.set(purity_site(member), code)

    fn record_field_help(self, layout: RecordLayout, field: Node) -> string:
        let fallback = `Use one of the record's declared fields`
        if field.value != 'code':
            return fallback
        let domain = match layout.name:
            'sigil_module_3_std_5_files_2_io___IoError' => 'io'
            'sigil_module_3_std_7_network_3_net___NetError' => 'net'
            'sigil_module_3_std_6_system_7_process___ProcessError' => 'process'
            'sigil_module_3_std_6_system_6_shared___SharedError' => 'shared'
            'sigil_module_3_std_10_concurrent_6_worker___WorkerError' => 'worker'
            'sigil_module_3_std_7_numbers_6_matrix___MatrixError' => 'matrix'
            'sigil_module_3_std_7_numbers_6_random___RandomError' => 'random'
            _ => ''
        if domain == '':
            return fallback
        let field_type = layout.field('reason')
        if field_type is not RecordField:
            return fallback
        let reason = self.records.enum_type(field_type.kind)
        if reason is not EnumLayout or reason.variants.len() == 0:
            return fallback
        let code = self.compared_error_codes.get(purity_site(field), '')
        let parts: list[string] = []
        for word in code.split('_'):
            if word.len() > 0:
                parts.append(word.slice(0, 1).upper())
                parts.append(word.slice(1, word.len()).lower())
        let variant = ''.join(parts)
        let name = reason.source_name
        if reason.records.get(variant) is not None:
            return `Compare 'reason' with {name}.{variant} instead, and import {name}`
        if code == `{domain}_failure` and reason.records.get('Other') is not None:
            return ''.join(['Match \'reason\' instead, with `Other { errno }` of ', name, ' for this code'])
        return `Use 'reason', a value of the enum {name}, such as {name}.{reason.variants.get(0)}`

    fn unknown_record_field(self, layout: RecordLayout, field: Node, message: string) -> None:
        self.error(field.token, 'E0308', message,
                   note=`Record '{layout.source_name}' does not declare a field named '{field.value}'`,
                   help=self.record_field_help(layout, field))
