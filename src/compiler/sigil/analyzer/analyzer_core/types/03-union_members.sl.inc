    # Shared by type tests and typed match patterns, as in unions/members.py.
    fn reject_member_subject(self, subject: string, token: Token) -> None:
        let shown = self.records.shown(refinement_storage(subject), source_types=true)
        if self.records.junction(subject):
            self.error(token, 'E0323', `Type test requires a union, Option or protocol subject, got junction {shown}`,
                       note='A junction holds several values at once; it is not a union',
                       help='Operations on a junction already apply to each member with its own type')
            return
        if subject.starts_with('.row.'):
            self.error(token, 'E0313', `Type test on row value of type {shown}`,
                       note='A row hides the record type it holds',
                       help='Use a row tail \'...R\' to keep the caller\'s record type')
            return
        let note = subject.starts_with('$') ? 'A type parameter is not a union; its answer would differ between specializations' : 'The answer is known from the static type'
        let advice = self.records.enum_type(subject) is EnumLayout ? 'Compare with `==`, or use `match`, to test the variant' : 'Test a value whose type is Union[...], Option[...] or a protocol'
        self.error(token, 'E0323', `Type test requires a union, Option or protocol subject, got {shown}`, note=note, help=advice)

    fn reject_member_type(self, token: Token, selected: string, subject: string) -> None:
        let members: list[string] = []
        for member in self.union_members(subject):
            members.append(self.records.shown(member, source_types=true))
        let optional = self.records.base(subject) == 'Option'
        if optional:
            members.append('None')
        let requested = self.records.shown(selected, source_types=true)
        let shown = self.records.shown(subject, source_types=true)
        self.error(token, 'E0322', `{requested} is not a member of {shown}`,
                   note=`members are {', '.join(members)}`,
                   help=optional ? 'Test for one of the members, or match None for absence' : 'Test for one of the members')

    fn pattern_names(self, types: list[string]) -> list[string]:
        let names: list[string] = []
        for kind in types:
            names.append(self.records.shown(kind, source_types=true))
        names.sort()
        return names

    fn pattern_subject(self, subject: string) -> string:
        if self.records.base(subject) != 'Union':
            return self.records.shown(subject, source_types=true)
        let names = self.pattern_names(self.union_members(subject))
        return `Union[{', '.join(names)}]`

    fn pattern_member_note(self, subject: string) -> string:
        let names = self.pattern_names(self.union_members(subject))
        if self.records.base(subject) == 'Option':
            names.insert(0, 'None')
        return `members are {', '.join(names)}`

    fn reject_union_literal(self, token: Token, subject: string, actual: string) -> None:
        self.error(token, 'E0322', `No member of {self.pattern_subject(subject)} holds a {actual} literal`,
                   note=self.pattern_member_note(subject), help='Match a literal of one of the members')

    fn reject_missing_members(self, token: Token, subject: string, patterns: list[Node]) -> None:
        let missing: list[string] = []
        for member in self.union_members(subject):
            if self.covered_member(member, patterns):
                continue
            let label = self.records.shown(member, source_types=true)
            if member == 'bool':
                for pattern in patterns:
                    if pattern.kind == 'BooleanLiteral':
                        label := pattern.value == 'true' ? 'false' : 'true'
            missing.append(label)
        missing.sort()
        if self.records.base(subject) == 'Option':
            let absent = false
            for pattern in patterns:
                absent := absent or pattern.kind == 'NoneLiteral'
            if not absent:
                missing.append('None')
        let note = ''
        let help = 'Add a final `_` arm'
        if missing.len() > 0:
            let plural = missing.len() == 1 ? 'member' : 'members'
            note := `missing {plural}: {', '.join(missing)}`
            let first = missing.get(0)
            let example = first
            if first not in ['None', 'true', 'false'] and first != '':
                let name = first.slice(0, 1).lower()
                example := `{name}: {first}`
            help := ''.join(['Add an arm such as `', example, ' => ...`, or a final `_` arm'])
        self.error(token, 'E0320', `match does not cover every member of {self.pattern_subject(subject)}`,
                   note=note, help=help)
