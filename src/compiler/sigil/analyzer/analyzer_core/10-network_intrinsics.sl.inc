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
