    fn register_weak(self, anchor: Token) -> None:
        self.records.allow_open_weak := true
        let cell = self.native_handle('Cell', false)
        let generic = GenericParameters()
        generic.names.append('T')
        let found = self.records.apply_type('Option', ['$T'])
        self.register_std_native(anchor, 'cell_of', 'sigil_weak_cell_of', ['object'], ['$T'], cell, generics=generic)
        self.register_std_native(anchor, 'object_of', 'sigil_weak_object', ['cell'], [cell], found, generics=generic)
        self.register_std_native(anchor, 'identity_of', 'sigil_weak_identity', ['cell'], [cell], 'int64')
