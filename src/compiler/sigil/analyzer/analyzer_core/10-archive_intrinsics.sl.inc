    fn register_archive(self, anchor: Token) -> None:
        let packer = self.native_handle('Packer', false)
        let file = 'sigil_module_3_std_5_files_2_io___FileHandle'
        let io_error = 'sigil_module_3_std_5_files_2_io___IoError'
        let opened = self.records.apply_type('Result', [file, io_error])
        let bytes = self.records.apply_type('list', ['byte'])
        self.records.native_handles.add(file)
        self.records.import_named_type('FileHandle', file, self.records)
        self.register_std_native(anchor, 'open_file', 'sigil_fs_open_file', ['path', 'how'], ['string', 'int32'], opened, blocking=true)
        self.register_std_native(anchor, 'layer', 'sigil_gzip_layer', ['file', 'level'], [file, 'int32'], 'none')
        self.register_std_native(anchor, 'open_part', 'sigil_archive_open_part',
                                 ['file', 'name', 'start', 'stored', 'form', 'skip', 'size', 'crc', 'lock', 'password', 'check'],
                                 [file, 'string', 'int64', 'int64', 'int32', 'int64', 'int64', 'int64', 'int32', 'string', 'byte'],
                                 opened, blocking=true)
        self.register_std_native(anchor, 'can_lock', 'sigil_archive_can_lock', [], [], 'bool')
        self.register_std_native(anchor, 'packer_new', 'sigil_archive_packer_new', ['level', 'password', 'salt'],
                                 ['int32', 'string', bytes], packer)
        self.register_std_native(anchor, 'packer_crc', 'sigil_archive_packer_crc', ['packer'], [packer], 'int64')
        self.register_std_native(anchor, 'pack', 'sigil_archive_pack', ['packer', 'data', 'last'], [packer, bytes, 'bool'], bytes)
