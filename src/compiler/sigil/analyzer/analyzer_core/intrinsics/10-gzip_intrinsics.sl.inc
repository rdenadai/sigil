    fn register_gzip(self, anchor: Token) -> None:
        let stream = self.native_handle('Stream', false)
        let file = 'sigil_module_3_std_5_files_2_io___FileHandle'
        let io_error = 'sigil_module_3_std_5_files_2_io___IoError'
        let opened = self.records.apply_type('Result', [file, io_error])
        let bytes = self.records.apply_type('list', ['byte'])
        self.records.native_handles.add(file)
        self.register_std_native(anchor, 'open_file', 'sigil_fs_open_file', ['path', 'how'], ['string', 'int32'], opened, blocking=true)
        self.register_std_native(anchor, 'stream_new', 'sigil_gzip_stream_new', [], [], stream)
        self.register_std_native(anchor, 'pack', 'sigil_gzip_pack', ['stream', 'data', 'last', 'level'],
                                 [stream, bytes, 'bool', 'int32'], bytes)
        self.register_std_native(anchor, 'unpack', 'sigil_gzip_unpack', ['stream', 'data', 'limit'], [stream, bytes, 'int64'], bytes)
        self.register_std_native(anchor, 'problem', 'sigil_gzip_problem', ['stream', 'ended'], [stream, 'bool'], 'int32')
        self.register_std_native(anchor, 'layer', 'sigil_gzip_layer', ['file', 'level'], [file, 'int32'], 'none')
