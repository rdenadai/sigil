    fn register_digest(self, anchor: Token) -> None:
        let state = self.native_handle('State', false)
        let bytes = self.records.apply_type('list', ['byte'])
        self.register_std_native(anchor, 'digest_of', 'sigil_digest_of', ['kind', 'data'], ['int32', bytes], bytes, is_pure=true)
        self.register_std_native(anchor, 'signed', 'sigil_digest_hmac_sha256', ['key', 'data'], [bytes, bytes], bytes, is_pure=true)
        self.register_std_native(anchor, 'equal_bytes', 'sigil_digest_same', ['first', 'second'], [bytes, bytes], 'bool', is_pure=true)
        self.register_std_native(anchor, 'checksum', 'sigil_digest_crc32', ['data'], [bytes], 'int64', is_pure=true)
        self.register_std_native(anchor, 'state_new', 'sigil_digest_state_new', ['kind'], ['int32'], state)
        self.register_std_native(anchor, 'state_add', 'sigil_digest_add', ['state', 'data'], [state, bytes], 'none')
        self.register_std_native(anchor, 'state_finish', 'sigil_digest_finish', ['state'], [state], bytes)
        self.register_std_native(anchor, 'new_salt', 'sigil_password_salt', [], [], bytes)
        self.register_std_native(anchor, 'scrypt', 'sigil_password_scrypt', ['password', 'salt', 'cost', 'block', 'lanes'],
                                 [bytes, bytes, 'int32', 'int32', 'int32'], bytes, blocking=true)
