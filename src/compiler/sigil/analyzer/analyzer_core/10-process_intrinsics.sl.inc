    fn native_handle(self, name: string, exported: bool) -> string:
        let qualified = self.record_identity(name)
        self.records.native_handles.add(qualified)
        self.records.import_named_type(name, qualified, self.records)
        if exported:
            self.exports.named_types.set(name, qualified)
        return qualified

    fn process_task(self, result: string, failure: string) -> string:
        return self.records.apply_type('Task', [self.records.apply_type('Result', [result, failure])])

    fn register_process(self, anchor: Token) -> None:
        let child = self.native_handle('Child', true)
        let pipe = self.native_handle('Pipe', true)
        let failure = self.record_identity('ProcessError')
        let status = self.record_identity('ExitStatus')
        let bytes = self.records.apply_type('list', ['byte'])
        let strings = self.records.apply_type('list', ['string'])
        let maybe_bytes = self.records.apply_type('Option', [bytes])
        let close_task = self.process_task('none', failure)
        let find_pipe = self.records.apply_type('Result', [pipe, failure])
        let signal_child = self.records.apply_type('Result', ['none', failure])
        self.register_std_native(anchor, 'start_child', 'sigil_process_start',
                                 ['program', 'args', 'cwd', 'has_cwd', 'names', 'values', 'inherit_env',
                                  'stdin', 'stdout', 'stderr', 'kill_on_drop'],
                                 ['string', strings, 'string', 'int32', strings, strings, 'int32',
                                  'int32', 'int32', 'int32', 'int32'], self.process_task(child, failure))
        self.register_std_native(anchor, 'child_pipe', 'sigil_process_pipe', ['child', 'index'], [child, 'int32'], find_pipe)
        self.register_std_native(anchor, 'read_all', 'sigil_stream_read_all', ['pipe'], [pipe], self.process_task(bytes, failure))
        self.register_std_native(anchor, 'wait', 'sigil_process_wait', ['child'], [child], self.process_task(status, failure), exported=true)
        self.register_std_native(anchor, 'kill', 'sigil_process_kill', ['child', 'signal'], [child, 'int32'], signal_child, exported=true)
        self.register_std_native(anchor, 'pid', 'sigil_process_pid', ['child'], [child], 'int32', exported=true)
        self.register_std_native(anchor, 'read', 'sigil_stream_read', ['pipe', 'count'], [pipe, 'int32'], self.process_task(maybe_bytes, failure), exported=true)
        self.register_std_native(anchor, 'write', 'sigil_stream_write', ['pipe', 'data'], [pipe, bytes], close_task, exported=true)
        self.register_std_native(anchor, 'close', 'sigil_stream_close', ['pipe'], [pipe], close_task, exported=true)
        self.register_std_native(anchor, 'id', 'sigil_process_id', [], [], 'int32', exported=true)
        self.register_std_native(anchor, 'exit', 'sigil_process_exit', ['code'], ['int32'], 'none', exported=true)
        self.register_std_native(anchor, 'wait_for_stop', 'sigil_process_wait_for_stop', [], [], self.records.apply_type('Task', ['int32']), exported=true)
        self.register_std_native(anchor, 'finish_within', 'sigil_process_finish_within', ['limit'], ['sigil_module_3_std_6_chrono_4_time___Duration'], 'none', exported=true)
