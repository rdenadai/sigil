    fn register_binary(self, anchor: Token) -> None:
        let data = self.records.apply_type('list', ['byte'])
        self.register_std_native(anchor, 'float_bits', 'sigil_encoding_float_bits', ['value', 'bytes'],
                                 ['float64', 'int64'], 'int64', is_pure=true)
        self.register_std_native(anchor, 'float_of', 'sigil_encoding_float_of', ['bits', 'bytes'],
                                 ['int64', 'int64'], 'float64', is_pure=true)
        self.register_std_native(anchor, 'part_of', 'sigil_encoding_part', ['data', 'start', 'count'],
                                 [data, 'int64', 'int64'], data, is_pure=true)
        self.register_std_native(anchor, 'append_bytes', 'sigil_encoding_append_bytes', ['target', 'source', 'start', 'end'],
                                 [data, data, 'int64', 'int64'], 'none')
