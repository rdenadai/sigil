    fn native_handle(self, name: string, exported: bool, arity: int64 = 0) -> string:
        let qualified = self.record_identity(name)
        self.records.native_handles.add(qualified)
        if arity != 0:
            self.records.native_handle_arities.set(qualified, arity)
        self.records.import_named_type(name, qualified, self.records)
        if exported:
            self.exports.named_types.set(name, qualified)
        return qualified

    fn native_task(self, result: string, failure: string) -> string:
        return self.records.apply_type('Task', [self.records.apply_type('Result', [result, failure])])

    fn register_shared_memory(self, anchor: Token) -> None:
        let buffer = self.native_handle('SharedBuffer', true)
        let failure = self.record_identity('SharedError')
        let mapped = self.records.apply_type('Result', [buffer, failure])
        let removed = self.records.apply_type('Result', ['none', failure])
        let bytes = self.records.apply_type('list', ['byte'])
        self.register_std_native(anchor, 'create', 'sigil_shared_create', ['name', 'size'], ['string', 'int64'], mapped, exported=true)
        self.register_std_native(anchor, 'open', 'sigil_shared_open', ['name'], ['string'], mapped, exported=true)
        self.register_std_native(anchor, 'unlink', 'sigil_shared_unlink', ['name'], ['string'], removed, exported=true)
        self.register_std_native(anchor, 'allocate', 'sigil_shared_allocate', ['size'], ['int64'], mapped, exported=true)
        self.register_std_native(anchor, 'size', 'sigil_shared_size', ['buffer'], [buffer], 'int64', exported=true)
        self.register_std_native(anchor, 'read_bytes', 'sigil_shared_read_bytes', ['buffer', 'offset', 'count'], [buffer, 'int64', 'int64'], bytes, exported=true)
        self.register_std_native(anchor, 'write_bytes', 'sigil_shared_write_bytes', ['buffer', 'offset', 'data'], [buffer, 'int64', bytes], 'none', exported=true)
        let position = ['buffer', 'offset']
        let position_types = [buffer, 'int64']
        for view in [('u8', 'byte'), ('i32', 'int32'), ('i64', 'int64'), ('f64', 'float64')]:
            let (suffix, kind) = view
            self.register_std_native(anchor, `get_{suffix}`, `sigil_shared_get_{suffix}`, position, position_types, kind, exported=true)
            self.register_std_native(anchor, `set_{suffix}`, `sigil_shared_set_{suffix}`, ['buffer', 'offset', 'value'], [buffer, 'int64', kind], 'none', exported=true)
            if suffix in ['i32', 'i64']:
                self.register_std_native(anchor, `atomic_load_{suffix}`, `sigil_shared_atomic_load_{suffix}`, position, position_types, kind, exported=true)
                self.register_std_native(anchor, `atomic_store_{suffix}`, `sigil_shared_atomic_store_{suffix}`, ['buffer', 'offset', 'value'], [buffer, 'int64', kind], 'none', exported=true)
                self.register_std_native(anchor, `atomic_add_{suffix}`, `sigil_shared_atomic_add_{suffix}`, ['buffer', 'offset', 'delta'], [buffer, 'int64', kind], kind, exported=true)
                self.register_std_native(anchor, `compare_exchange_{suffix}`, `sigil_shared_compare_exchange_{suffix}`,
                                         ['buffer', 'offset', 'expected', 'desired'], [buffer, 'int64', kind, kind], kind, exported=true)

    fn register_process(self, anchor: Token) -> None:
        let child = self.native_handle('Child', true)
        let pipe = self.native_handle('Pipe', true)
        let failure = self.record_identity('ProcessError')
        let status = self.record_identity('ExitStatus')
        let bytes = self.records.apply_type('list', ['byte'])
        let strings = self.records.apply_type('list', ['string'])
        let maybe_bytes = self.records.apply_type('Option', [bytes])
        let close_task = self.native_task('none', failure)
        let find_pipe = self.records.apply_type('Result', [pipe, failure])
        let signal_child = self.records.apply_type('Result', ['none', failure])
        self.register_std_native(anchor, 'start_child', 'sigil_process_start',
                                 ['program', 'args', 'cwd', 'has_cwd', 'names', 'values', 'inherit_env',
                                  'stdin', 'stdout', 'stderr', 'kill_on_drop'],
                                 ['string', strings, 'string', 'int32', strings, strings, 'int32',
                                  'int32', 'int32', 'int32', 'int32'], self.native_task(child, failure))
        self.register_std_native(anchor, 'child_pipe', 'sigil_process_pipe', ['child', 'index'], [child, 'int32'], find_pipe)
        self.register_std_native(anchor, 'read_all', 'sigil_stream_read_all', ['pipe'], [pipe], self.native_task(bytes, failure))
        self.register_std_native(anchor, 'wait', 'sigil_process_wait', ['child'], [child], self.native_task(status, failure), exported=true)
        self.register_std_native(anchor, 'kill', 'sigil_process_kill', ['child', 'signal'], [child, 'int32'], signal_child, exported=true)
        self.register_std_native(anchor, 'pid', 'sigil_process_pid', ['child'], [child], 'int32', exported=true)
        self.register_std_native(anchor, 'read', 'sigil_stream_read', ['pipe', 'count'], [pipe, 'int32'], self.native_task(maybe_bytes, failure), exported=true)
        self.register_std_native(anchor, 'write', 'sigil_stream_write', ['pipe', 'data'], [pipe, bytes], close_task, exported=true)
        self.register_std_native(anchor, 'close', 'sigil_stream_close', ['pipe'], [pipe], close_task, exported=true)
        self.register_std_native(anchor, 'id', 'sigil_process_id', [], [], 'int32', exported=true)
        self.register_std_native(anchor, 'exit', 'sigil_process_exit', ['code'], ['int32'], 'none', exported=true)
        self.register_std_native(anchor, 'wait_for_stop', 'sigil_process_wait_for_stop', [], [], self.records.apply_type('Task', ['int32']), exported=true)
        self.register_std_native(anchor, 'finish_within', 'sigil_process_finish_within', ['limit'], ['sigil_module_3_std_6_chrono_4_time___Duration'], 'none', exported=true)
