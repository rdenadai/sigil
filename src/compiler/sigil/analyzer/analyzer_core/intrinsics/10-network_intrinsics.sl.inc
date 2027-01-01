    fn register_network(self, anchor: Token) -> None:
        let stream = self.native_handle('TcpStream', true)
        let listener = self.native_handle('TcpListener', true)
        let issue = self.record_identity('NetError')
        let bytes = self.records.apply_type('list', ['byte'])
        let addresses = self.records.apply_type('list', ['string'])
        let maybe_bytes = self.records.apply_type('Option', [bytes])
        let opened = self.native_task(stream, issue)
        let finished = self.native_task('none', issue)
        let plain = Node('BooleanLiteral', 'false', anchor, [])
        let absent = Node('StringLiteral', '', anchor, [])
        self.register_std_native(anchor, 'resolve', 'sigil_net_resolve', ['host'], ['string'], self.native_task(addresses, issue), exported=true)
        self.register_std_native(anchor, 'connect', 'sigil_tls_connect', ['host', 'port', 'tls', 'trust'],
                                 ['string', 'int32', 'bool', 'string'], opened, exported=true, defaults=[plain, absent])
        self.register_std_native(anchor, 'listen', 'sigil_tls_listen', ['host', 'port', 'shared', 'certificate', 'key'],
                                 ['string', 'int32', 'bool', 'string', 'string'], self.native_task(listener, issue),
                                 exported=true, defaults=[plain, absent, absent])
        self.register_std_native(anchor, 'accept', 'sigil_listener_accept', ['listener'], [listener], opened, exported=true)
        self.register_std_native(anchor, 'port', 'sigil_listener_port', ['listener'], [listener], 'int32', exported=true)
        self.register_std_native(anchor, 'stop', 'sigil_listener_stop', ['listener'], [listener], 'none', exported=true)
        self.register_std_native(anchor, 'peer_host', 'sigil_stream_peer_host', ['stream'], [stream], 'string')
        self.register_std_native(anchor, 'peer_port', 'sigil_stream_peer_port', ['stream'], [stream], 'int32')
        self.register_std_native(anchor, 'read', 'sigil_stream_read', ['stream', 'count'], [stream, 'int32'],
                                 self.native_task(maybe_bytes, issue), exported=true)
        self.register_std_native(anchor, 'write', 'sigil_stream_write', ['stream', 'data'], [stream, bytes], finished, exported=true)
        self.register_std_native(anchor, 'close', 'sigil_stream_close', ['stream'], [stream], finished, exported=true)
        self.register_std_native(anchor, 'append_bytes', 'sigil_encoding_append_bytes', ['target', 'source', 'start', 'end'],
                                 [bytes, bytes, 'int64', 'int64'], 'none')

    fn register_http(self, anchor: Token) -> None:
        if self.module_name == 'std.network.http.wire':
            let bytes = self.records.apply_type('list', ['byte'])
            let stream = 'sigil_module_3_std_7_network_3_net___TcpStream'
            self.register_std_native(anchor, 'line_end', 'sigil_http_line_end', ['data', 'start'], [bytes, 'int64'], 'int64')
            self.register_std_native(anchor, 'append_bytes', 'sigil_encoding_append_bytes', ['target', 'source', 'start', 'end'],
                                     [bytes, bytes, 'int64', 'int64'], 'none')
            self.register_std_native(anchor, 'text_between', 'sigil_string_decode_part', ['data', 'start', 'end'],
                                     [bytes, 'int64', 'int64'], 'string')
            self.register_std_native(anchor, 'is_silent', 'sigil_stream_is_silent', ['stream'], [stream], 'bool')
            self.register_std_native(anchor, 'is_secure', 'sigil_stream_is_secure', ['stream'], [stream], 'bool')
        else if self.module_name == 'std.network.http.messages':
            let bytes = self.records.apply_type('list', ['byte'])
            let maybe_bytes = self.records.apply_type('Option', [bytes])
            let file = 'sigil_module_3_std_5_files_2_io___FileHandle'
            let info = 'sigil_module_3_std_5_files_2_fs___FileInfo'
            let issue = 'sigil_module_3_std_5_files_2_io___IoError'
            self.records.native_handles.add(file)
            self.register_std_native(anchor, 'file_details', 'sigil_fs_stat_path', ['path'], ['string'],
                                     self.records.apply_type('Result', [info, issue]))
            self.register_std_native(anchor, 'open_file', 'sigil_fs_open_file', ['path', 'how'], ['string', 'int32'],
                                     self.records.apply_type('Result', [file, issue]))
            self.register_std_native(anchor, 'size_of', 'sigil_file_size', ['source'], [file],
                                     self.records.apply_type('Result', ['int64', issue]))
            self.register_std_native(anchor, 'read_part', 'sigil_file_read', ['source', 'count'], [file, 'int32'],
                                     self.records.apply_type('Result', [maybe_bytes, issue]))
        else if self.module_name == 'std.network.http.server':
            let listener = 'sigil_module_3_std_7_network_3_net___TcpListener'
            self.register_std_native(anchor, 'log_line', 'sigil_http_log', ['line'], ['string'], 'none')
            self.register_std_native(anchor, 'is_open', 'sigil_listener_is_open', ['listener'], [listener], 'bool')
        else:
            let task = self.records.apply_type('Task', ['none'])
            let callback_type = self.records.apply_type(callable_effect_family('Callable', ['Blocking']), ['none'])
            self.register_std_native(anchor, 'run', 'sigil_http_run', ['work'], [task], 'none', blocking=true)
            self.register_std_native(anchor, 'call', 'sigil_http_call', ['work'], [callback_type], 'none')
