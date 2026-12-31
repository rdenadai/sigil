    fn register_sqlite(self, anchor: Token) -> None:
        let connection = self.native_handle('Connection', false)
        let request = self.native_handle('Request', false)
        let bytes = self.records.apply_type('list', ['byte'])
        let stored = self.records.union_type(['int64', 'float64', 'string', bytes])
        let value = self.records.apply_type('Option', [stored])
        let row = self.records.apply_type('map', ['string', value])
        let accepted = self.records.union_type(['bool', 'int64', 'float64', 'string', bytes])
        let given = self.records.apply_type('Option', [accepted])
        let items = self.records.apply_type('list', [given])
        let fields = self.records.apply_type('map', ['string', given])
        let values = self.records.union_type([items, fields])
        for name, kind in {'Value': value, 'Row': row, 'Given': given, 'Values': values}:
            self.records.import_named_type(name, kind, self.records)
        self.exports.named_types.set('Value', value)
        self.exports.named_types.set('Row', row)

        self.register_std_native(anchor, 'connection_new', 'sigil_sqlite_connection_new',
                                 ['path', 'mode', 'wait', 'wal'], ['string', 'int32', 'int64', 'bool'], connection)
        self.register_std_native(anchor, 'request_new', 'sigil_sqlite_request_new',
                                 ['connection', 'kind', 'sql'], [connection, 'int32', 'string'], request)
        self.register_std_native(anchor, 'within', 'sigil_sqlite_within', ['request', 'owner'], [request, request], 'none')
        self.register_std_native(anchor, 'bind_null', 'sigil_sqlite_bind_null', ['request', 'name'], [request, 'string'], 'none')
        for name, kind in {'int': 'int64', 'real': 'float64', 'text': 'string', 'bytes': bytes}:
            self.register_std_native(anchor, `bind_{name}`, `sigil_sqlite_bind_{name}`,
                                     ['request', 'name', 'value'], [request, 'string', kind], 'none')
        self.register_std_native(anchor, 'now', 'sigil_sqlite_now', ['request'], [request], 'none', blocking=true)
        self.register_std_native(anchor, 'pull', 'sigil_sqlite_pull', ['request'], [request], 'none')
        let later = self.records.apply_type('Task', ['none'])
        self.register_std_native(anchor, 'later', 'sigil_sqlite_later', ['request'], [request], later)
        self.register_std_native(anchor, 'last_id', 'sigil_sqlite_last_id', ['connection'], [connection], 'int64')
        self.register_std_native(anchor, 'column_name', 'sigil_sqlite_column_name', ['request', 'column'], [request, 'int64'], 'string')

        let answer = {'reason': 'int32', 'code': 'int32', 'message': 'string', 'changes': 'int64',
                      'finished': 'bool', 'row_count': 'int64', 'column_count': 'int64'}
        for name, kind in answer:
            self.register_std_native(anchor, name, `sigil_sqlite_{name}`, ['request'], [request], kind)
        let text = self.records.apply_type('Option', ['string'])
        let cells = {'kind': 'int32', 'int': 'int64', 'real': 'float64', 'text': text, 'bytes': bytes}
        for name, kind in cells:
            self.register_std_native(anchor, `{name}_at`, `sigil_sqlite_{name}_at`,
                                     ['request', 'row', 'column'], [request, 'int64', 'int64'], kind)
