    fn register_regex(self, anchor: Token) -> None:
        let program = self.records.apply_type('list', ['int32'])
        let positions = self.records.apply_type('list', ['int64'])
        let issue = self.record_identity('RegexError')
        let parsed = self.records.apply_type('Result', [program, issue])
        self.register_std_native(anchor, 'parse_program', 'sigil_regex_parse', ['pattern'], ['string'], parsed, is_pure=true)
        self.register_std_native(anchor, 'compile_program', 'sigil_regex_compile', ['pattern'], ['string'], program, is_pure=true)
        self.register_std_native(anchor, 'matches', 'sigil_regex_match', ['program', 'text'], [program, 'string'], 'bool', is_pure=true)
        self.register_std_native(anchor, 'places', 'sigil_regex_places', ['program', 'text', 'most'],
                                 [program, 'string', 'int64'], positions, is_pure=true)
        self.register_std_native(anchor, 'part', 'sigil_regex_part', ['text', 'start', 'end'], ['string', 'int64', 'int64'], 'string', is_pure=true)
        self.register_std_native(anchor, 'replaced', 'sigil_regex_replace', ['program', 'text', 'with'],
                                 [program, 'string', 'string'], 'string', is_pure=true)
        self.register_std_native(anchor, 'group_named', 'sigil_regex_group_named', ['program', 'name'], [program, 'string'], 'int64', is_pure=true)
        self.register_std_native(anchor, 'group_numbered', 'sigil_regex_group_numbered', ['program', 'number'],
                                 [program, 'int64'], 'int64', is_pure=true)
