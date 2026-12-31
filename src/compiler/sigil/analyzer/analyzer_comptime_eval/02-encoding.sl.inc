    fn module_encoding(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if node.kind != 'CallExpression' or node.children.len() != 1:
            return Err(unsupported(node))
        let argument = node.children.get(0)
        let source = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
        if node.value == 'utf8_len':
            let text = try self.evaluate(source, locals, depth, 'string')
            if text.kind != 'string':
                return Err(unsupported(argument))
            # The compiler that builds these sources may not know utf8_len yet.
            return Ok(ConstantValue('int64', encoding.utf8(text.text).len()))
        if node.value == 'utf8':
            let text = try self.evaluate(source, locals, depth, 'string')
            if text.kind != 'string':
                return Err(unsupported(argument))
            if text.text.len() > 131072:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            let bytes = encoding.utf8(text.text)
            if bytes.len() > 131072:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            return Ok(self.constant_bytes(bytes))
        if node.value in ['from_hex', 'from_base64', 'from_base64_url', 'from_utf8']:
            let owner = self.modules.get('std.formats.encoding')
            if owner is not ModuleExports:
                return Err(unsupported(node))
            let signature = owner.functions.get(node.value)
            if signature is not Signature:
                return Err(unsupported(node))
            let kind = signature.return_type
            self.records.import_type(kind, self.call_layouts('std.formats.encoding'))
            let problem = self.records.arguments(kind).get(1)
            if node.value == 'from_utf8':
                let input = try self.evaluate(source, locals, depth, self.records.apply_type('list', ['byte']))
                let bytes = try self.byte_input(input)
                return match encoding.from_utf8(bytes):
                    Ok(text) => Ok(ConstantValue(kind, items=[string_value(text)], variant='Ok'))
                    Err(issue) => Ok(self.encoding_failure(kind, problem, issue.message, issue.position))
            let text = try self.evaluate(source, locals, depth, 'string')
            let decoded = match node.value:
                'from_hex' => encoding.from_hex(text.text)
                'from_base64' => encoding.from_base64(text.text)
                _ => encoding.from_base64_url(text.text)
            return match decoded:
                Ok(data) => Ok(ConstantValue(kind, items=[self.constant_bytes(data)], variant='Ok'))
                Err(issue) => Ok(self.encoding_failure(kind, problem, issue.message, issue.position))
        if node.value not in ['hex', 'base64', 'base64_url', 'from_utf8_lossy']:
            return Err(unsupported(node))
        let bytes = try self.evaluate(source, locals, depth, self.records.apply_type('list', ['byte']))
        let input = try self.byte_input(bytes)
        let text = match node.value:
            'hex' => encoding.hex(input)
            'base64' => encoding.base64(input)
            'base64_url' => encoding.base64_url(input)
            _ => encoding.from_utf8_lossy(input)
        return Ok(string_value(text))

    fn constant_utf8_part(self, bytes: ConstantValue, first: int64, last: int64) -> Result[ConstantValue, ConstantProblem]:
        if first < 0 or last < first or last > bytes.items.len():
            return Err(constant_failure('invalid UTF-8 slice bounds'))
        self.steps += last - first
        if self.exhausted():
            return Err(step_limit())
        let data: list[byte] = []
        for index in first..last:
            let item = bytes.items.get(index)
            if item.kind != 'byte':
                return Err(ConstantProblem { message: 'comptime UTF-8 decoding expects bytes' })
            data.append(byte(item.number))
        return Ok(string_value(encoding.from_utf8_lossy(data)))

    fn encoding_failure(self, kind: string, problem: string, message: string, position: int64) -> ConstantValue:
        let fields = [string_value(message), ConstantValue('int64', position)]
        let issue = ConstantValue(problem, items=fields, fields=['message', 'position'])
        return ConstantValue(kind, items=[issue], variant='Err')
