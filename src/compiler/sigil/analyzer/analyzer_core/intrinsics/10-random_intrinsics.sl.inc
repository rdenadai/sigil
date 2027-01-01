    fn register_random_natives(self, anchor: Token) -> None:
        let bytes = self.records.apply_type('list', ['byte'])
        let issue = self.record_identity('RandomError')
        let result = self.records.apply_type('Result', [bytes, issue])
        self.register_std_native(anchor, 'system_seed', 'sigil_entropy_seed', [], [], 'int64')
        self.register_std_native(anchor, 'secure_bytes', 'sigil_entropy_bytes', ['count'], ['int64'], result, exported=true)
