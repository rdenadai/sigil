    fn register_std_native(self, anchor: Token, name: string, implementation: string,
                               parameter_names: list[string], kinds: list[string], result: string,
                               exported: bool = false, blocking: bool = false, is_pure: bool = false,
                               atomic_default: bool = false, generics: Option[GenericParameters] = None,
                               defaults: list[Node] = []) -> None:
        let parameters: list[Node] = []
        for index in 0..kinds.len():
            let annotation = Node('TypeAnnotation', kinds.get(index), anchor, [])
            let children = [annotation]
            let offset = index - (kinds.len() - defaults.len())
            if offset >= 0:
                let initializer = defaults.get(offset)
                self.annotate(initializer, kinds.get(index))
                children.append(initializer)
            else if atomic_default and index + 1 == kinds.len():
                children.append(Node('BooleanLiteral', 'false', anchor, []))
            parameters.append(Node('Parameter', parameter_names.get(index), anchor, children))
        let signature = Signature(name, anchor, parameters, kinds, result, [], generics ?? self.empty_generics)
        signature.blocking := blocking
        signature.pure := is_pure
        self.register_intrinsic(signature, implementation, exported)

    fn register_file_io(self, anchor: Token) -> None:
        let file_type = self.native_handle('FileHandle', false)
        let issue = self.record_identity('IoError')
        let bytes = self.records.apply_type('list', ['byte'])
        let maybe_bytes = self.records.apply_type('Option', [bytes])
        let maybe_text = self.records.apply_type('Option', ['string'])
        let read_text = self.records.apply_type('Result', ['string', issue])
        let read_bytes = self.records.apply_type('Result', [bytes, issue])
        let write = self.records.apply_type('Result', ['none', issue])
        let line = self.records.apply_type('Result', [maybe_text, issue])
        let read = self.records.apply_type('Result', [maybe_bytes, issue])
        let number = self.records.apply_type('Result', ['int64', issue])
        let lines = self.records.apply_type('Iterator', ['string'])
        for prefix in ['file', 'buffer']:
            let blocking = prefix == 'file'
            let memory = prefix == 'buffer'
            self.register_std_native(anchor, `{prefix}_read`, 'sigil_file_read', ['source', 'count'], [file_type, 'int32'], read, blocking=blocking, is_pure=memory)
            self.register_std_native(anchor, `{prefix}_read_exact`, 'sigil_file_read_exact', ['source', 'count'], [file_type, 'int64'], read_bytes, blocking=blocking, is_pure=memory)
            self.register_std_native(anchor, `{prefix}_read_line`, 'sigil_file_read_line', ['source'], [file_type], line, blocking=blocking, is_pure=memory)
            self.register_std_native(anchor, `{prefix}_read_text`, 'sigil_file_read_text', ['source'], [file_type], read_text, blocking=blocking, is_pure=memory)
            self.register_std_native(anchor, `{prefix}_read_bytes`, 'sigil_file_read_bytes', ['source'], [file_type], read_bytes, blocking=blocking, is_pure=memory)
            self.register_std_native(anchor, `{prefix}_lines`, 'sigil_file_lines', ['source'], [file_type], lines, blocking=blocking, is_pure=memory)
            for name in ['write', 'write_line']:
                self.register_std_native(anchor, `{prefix}_{name}`, `sigil_file_{name}`, ['source', 'text'], [file_type, 'string'], write, blocking=blocking, is_pure=memory)
            self.register_std_native(anchor, `{prefix}_write_bytes`, 'sigil_file_write_bytes', ['source', 'data'], [file_type, bytes], write, blocking=blocking, is_pure=memory)
        for name in ['close', 'flush', 'sync']:
            self.register_std_native(anchor, `file_{name}`, `sigil_file_{name}`, ['source'], [file_type], write, blocking=true)
        for name in ['position', 'size']:
            self.register_std_native(anchor, `file_{name}`, `sigil_file_{name}`, ['source'], [file_type], number, blocking=true)
        self.register_std_native(anchor, 'file_seek', 'sigil_file_seek', ['source', 'position'], [file_type, 'int64'], write, blocking=true)
        self.register_std_native(anchor, 'file_truncate', 'sigil_file_truncate', ['source', 'size'], [file_type, 'int64'], write, blocking=true)
        self.register_std_native(anchor, 'file_is_terminal', 'sigil_file_is_terminal', ['source'], [file_type], 'bool')
        self.register_std_native(anchor, 'standard_file', 'sigil_file_standard', ['descriptor'], ['int32'], file_type)
        self.register_std_native(anchor, 'buffer_new', 'sigil_file_memory', ['text'], ['string'], file_type, is_pure=true)
        self.register_std_native(anchor, 'buffer_text', 'sigil_file_memory_text', ['source'], [file_type], read_text, is_pure=true)
        self.register_std_native(anchor, 'buffer_content', 'sigil_file_memory_bytes', ['source'], [file_type], bytes, is_pure=true)
        self.register_std_native(anchor, 'buffer_size', 'sigil_file_memory_size', ['source'], [file_type], 'int64', is_pure=true)
        self.register_std_native(anchor, 'buffer_clear', 'sigil_file_memory_clear', ['source'], [file_type], 'none', is_pure=true)
        self.register_std_native(anchor, 'read_line', 'sigil_io_read_line', [], [], self.records.apply_type('Task', [line]), exported=true)
        self.register_std_native(anchor, 'read_text', 'sigil_io_read_text', ['path'], ['string'], self.records.apply_type('Task', [read_text]), exported=true)
        self.register_std_native(anchor, 'read_bytes', 'sigil_io_read_bytes', ['path'], ['string'], self.records.apply_type('Task', [read_bytes]), exported=true)
        let write_task = self.records.apply_type('Task', [write])
        self.register_std_native(anchor, 'write_text', 'sigil_io_write_text', ['path', 'text', 'atomic'], ['string', 'string', 'bool'], write_task, exported=true, atomic_default=true)
        self.register_std_native(anchor, 'write_bytes', 'sigil_io_write_bytes', ['path', 'data', 'atomic'], ['string', bytes, 'bool'], write_task, exported=true, atomic_default=true)

    fn register_filesystem(self, anchor: Token) -> None:
        # FileHandle is private to std.files.io, but its runtime constructors are here.
        let file_type = 'sigil_module_3_std_5_files_2_io___FileHandle'
        self.records.native_handles.add(file_type)
        let issue = 'sigil_module_3_std_5_files_2_io___IoError'
        let file_info = self.record_identity('FileInfo')
        let bytes = self.records.apply_type('list', ['byte'])
        let strings = self.records.apply_type('list', ['string'])
        let text = self.records.apply_type('Result', ['string', issue])
        let data = self.records.apply_type('Result', [bytes, issue])
        let names = self.records.apply_type('Result', [strings, issue])
        let status = self.records.apply_type('Result', ['none', issue])
        let file = self.records.apply_type('Result', [file_type, issue])
        let info = self.records.apply_type('Result', [file_info, issue])
        self.register_std_native(anchor, 'read_text', 'sigil_fs_read_text', ['path'], ['string'], text, exported=true, blocking=true)
        self.register_std_native(anchor, 'read_bytes', 'sigil_fs_read_bytes', ['path'], ['string'], data, exported=true, blocking=true)
        for name in ['read_lines', 'list_dir']:
            self.register_std_native(anchor, name, `sigil_fs_{name}`, ['path'], ['string'], names, exported=true, blocking=true)
        self.register_std_native(anchor, 'overwrite_text', 'sigil_fs_write_text', ['path', 'text'], ['string', 'string'], status, blocking=true)
        self.register_std_native(anchor, 'overwrite_bytes', 'sigil_fs_write_bytes', ['path', 'data'], ['string', bytes], status, blocking=true)
        self.register_std_native(anchor, 'replace_text', 'sigil_fs_replace_text', ['path', 'text'], ['string', 'string'], status, blocking=true)
        self.register_std_native(anchor, 'replace_bytes', 'sigil_fs_replace_bytes', ['path', 'data'], ['string', bytes], status, blocking=true)
        self.register_std_native(anchor, 'append_text', 'sigil_fs_append_text', ['path', 'text'], ['string', 'string'], status, exported=true, blocking=true)
        for name in ['rename', 'copy']:
            self.register_std_native(anchor, name, `sigil_fs_{name}`, ['source', 'target'], ['string', 'string'], status, exported=true, blocking=true)
        self.register_std_native(anchor, 'remove', 'sigil_fs_remove', ['path'], ['string'], status, exported=true, blocking=true)
        self.register_std_native(anchor, 'make_link', 'sigil_fs_make_link', ['target', 'path'], ['string', 'string'], status, exported=true, blocking=true)
        self.register_std_native(anchor, 'read_link', 'sigil_fs_read_link', ['path'], ['string'], text, exported=true, blocking=true)
        self.register_std_native(anchor, 'set_mode', 'sigil_fs_set_mode', ['path', 'mode'], ['string', 'int32'], status, exported=true, blocking=true)
        self.register_std_native(anchor, 'temp_dir', 'sigil_fs_temp_dir', [], [], text, exported=true, blocking=true)
        self.register_std_native(anchor, 'current_dir', 'sigil_fs_current_dir', [], [], text, exported=true)
        self.register_std_native(anchor, 'open_temporary', 'sigil_fs_open_temporary', [], [], file, blocking=true)
        self.register_std_native(anchor, 'open_file', 'sigil_fs_open_file', ['path', 'how'], ['string', 'int32'], file, blocking=true)
        for name in ['stat_path', 'stat_link']:
            self.register_std_native(anchor, name, `sigil_fs_{name}`, ['path'], ['string'], info, blocking=true)
        for name in ['make_one_dir', 'make_all_dirs', 'remove_empty_dir', 'remove_tree']:
            self.register_std_native(anchor, name, `sigil_fs_{name}`, ['path'], ['string'], status, blocking=true)
