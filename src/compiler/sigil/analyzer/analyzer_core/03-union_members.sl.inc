    # Shared by type tests and typed match patterns, as in unions/members.py.
    fn reject_member_subject(self, subject: string, token: Token) -> None:
        let shown = self.records.shown(subject, source_types=true)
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
