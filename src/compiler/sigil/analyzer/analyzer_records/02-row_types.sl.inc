    # Nested row keys are already encoded. Re-encoding their hex strings
    # would double the key at each level. Use g/h around embedded keys and
    # z at the outer boundary, all outside the alphabet of hexadecimal.
    fn row_identity(self, fields: string) -> string:
        let chunks = fields.split('.row.')
        let parts = ['.row.', encoding.hex(encoding.utf8(chunks.get(0)))]
        for index in 1..chunks.len():
            let chunk = chunks.get(index)
            let stop = chunk.find('z')
            if stop is None:
                parts.append(encoding.hex(encoding.utf8(`.row.{chunk}`)))
                continue
            parts.append('g')
            parts.append(chunk.slice(0, stop))
            parts.append('h')
            parts.append(encoding.hex(encoding.utf8(chunk.slice(stop + 1, chunk.len()))))
        parts.append('z')
        return ''.join(parts)

    fn row_type(self, node: Node, parameters: list[string], aliases: map[string, string], self_type: string, depth: int64 = 0) -> Result[string, AnalysisIssue]:
        let fields: map[string, string] = {}
        let open = false
        for field in node.children:
            let name = field.value
            if field.kind == 'RowTail':
                if name != '':
                    return Err(AnalysisIssue { token: node.token, code: 'E0314',
                                               message: `Row tail '...{name}' is only valid in the signature of a function that declares '{name}: row'`,
                                               help: `Declare '[{name}: row]' on the function, or use '{name}' directly inside its body` })
                open := true
                continue
            if fields.contains(name):
                return Err(AnalysisIssue { token: field.token, code: 'E0311', message: `Duplicate row field '{name}'` })
            let result = self.annotation(field.children.get(0), parameters, aliases, self_type, depth + 1)
            let kind = match result:
                Ok(value) => value
                Err(_) => ''
            if kind == '':
                return Err(AnalysisIssue { token: field.token, code: 'E0311', message: `Unknown type for row field '{name}'` })
            if kind.contains('$'):
                return Err(AnalysisIssue { token: field.token, code: 'E0311', message: `Row field '{name}' cannot use a type parameter`,
                                           help: 'Use a concrete field type, or a named protocol for a generic field' })
            fields.set(name, kind)
        let names = fields.keys()
        names.sort()
        let display: list[string] = []
        let identity: list[string] = []
        for name in names:
            let kind = fields.get(name, '')
            display.append(`{name}: {self.shown(kind, source_types=true)}`)
            identity.append(`{name}: {kind}`)
        if open:
            display.append('...')
            identity.append('...')
        let canonical = self.row_identity(','.join(identity))
        if self.protocols.get(canonical) is None:
            let shown = ''.join(['{', ', '.join(display), '}'])
            let layout = RecordLayout(canonical, node.token, GenericParameters(), shown)
            layout.row_open := open
            for name in names:
                layout.add(RecordField { name: name, kind: fields.get(name, ''), has_default: false })
            self.protocols.set(canonical, layout)
            self.local_protocols.add(canonical)
        return Ok(canonical)

    pub fn row_problem(self, actual: string, row: RecordLayout, token: Token) -> Option[AnalysisIssue]:
        if actual == row.name:
            return None
        let source = self.get(actual)
        let family = self.base(actual)
        if source is not RecordLayout or self.owner_of_variant(source.name) is not None:
            let kind = match family:
                'Union' => 'a union'
                _ => self.class_layouts.get(family) is ClassLayout ? 'a class' :
                    family.starts_with('.row.') ? 'another row' :
                    self.protocol_layout(family) is RecordLayout ? 'a protocol value' : 'not a record'
            return AnalysisIssue { token: token, code: 'E0301',
                message: `Type '{self.shown(actual, source_types=true)}' does not satisfy row type '{row.source_name}': it is {kind}`,
                note: 'Only records satisfy row types', help: 'Pass a record value, or use a row tail \'...R\' to keep the caller\'s type' }
        let bindings = self.bindings(source, actual)
        for required in row.fields:
            let field = source.field(required.name)
            let expected = self.shown(required.kind, source_types=true)
            if field is not RecordField:
                return AnalysisIssue { token: token, code: 'E0302',
                    message: `Record '{source.source_name}' has no field '{required.name}' required by row type '{row.source_name}'`,
                    help: `Add a '{required.name}: {expected}' field to '{source.source_name}'` }
            let obtained = self.substitute(field.kind, bindings)
            if obtained != required.kind:
                return AnalysisIssue { token: token, code: 'E0303',
                    message: `Record '{source.source_name}' field '{required.name}' has type '{self.shown(obtained, source_types=true)}', but row type '{row.source_name}' requires '{expected}'` }
        if not row.row_open:
            for field in source.fields:
                if row.field(field.name) is None:
                    return AnalysisIssue { token: token, code: 'E0310',
                        message: `Record '{source.source_name}' has field '{field.name}' that closed row type '{row.source_name}' does not list`,
                        help: 'Add \', ...\' to the row to accept extra fields' }
        return None
