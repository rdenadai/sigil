    # The encoding of the values of rows and cases and their text, of any type (SEP-122).
    fn register_typed_natives(self, anchor: Token) -> None:
        let generic = GenericParameters()
        generic.names.append('T')
        self.register_std_native(anchor, 'encoded_of', 'sigil_typed_encoding', ['value'], ['$T'], 'string', generics=generic)
        self.register_std_native(anchor, 'shown_of', 'sigil_typed_text', ['value'], ['$T'], 'string', generics=generic)

    fn register_collection_natives(self, anchor: Token) -> None:
        let generic = GenericParameters()
        generic.names.append('T')
        let values = self.records.apply_type('list', ['$T'])
        self.register_std_native(anchor, 'popcount', 'llvm.ctpop', ['bits'], ['int64'], 'int64', is_pure=true)
        self.register_std_native(anchor, 'list_held_once', 'sigil_list_held_once', ['values'], [values], 'bool',
                                 is_pure=true, generics=generic)
        self.register_std_native(anchor, 'item_held_once', 'sigil_item_held_once', ['values', 'index'], [values, 'int64'], 'bool',
                                 is_pure=true, generics=generic)
        self.register_std_native(anchor, 'object_held_once', 'sigil_object_held_once', ['value'], ['$T'], 'bool',
                                 is_pure=true, generics=generic)
        # These operations can call code supplied by the value.
        self.register_std_native(anchor, 'hash_of', 'sigil_value_hash', ['value'], ['$T'], 'int64', generics=generic)
        self.register_std_native(anchor, 'secret_hash_of', 'sigil_value_secret_hash', ['value'], ['$T'], 'int64', generics=generic)
        self.register_std_native(anchor, 'values_equal', 'sigil_values_equal', ['left', 'right'], ['$T', '$T'], 'bool',
                                 generics=generic)
        self.register_std_native(anchor, 'clone_of', 'sigil_value_clone', ['value'], ['$T'], '$T', generics=generic)
