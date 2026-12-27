    fn module_encoding(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if node.kind != 'CallExpression' or node.children.len() != 1:
            return Err(unsupported(node))
        let argument = node.children.get(0)
        let source = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
        if node.value == 'utf8':
            let text = try self.evaluate(source, locals, depth, 'string')
            if text.kind != 'string':
                return Err(unsupported(argument))
            if text.text.len() > 131072:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            let bytes = encoding.utf8(text.text)
            if bytes.len() > 131072:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            let items: list[ConstantValue] = []
            for code in bytes:
                items.append(ConstantValue('byte', int64(code)))
            return Ok(ConstantValue(self.records.apply_type('list', ['byte']), items=items))
        if node.value not in ['hex', 'base64', 'base64_url', 'from_utf8_lossy']:
            return Err(unsupported(node))
        let bytes = try self.evaluate(source, locals, depth, self.records.apply_type('list', ['byte']))
        let input: list[byte] = []
        for value in bytes.items:
            if value.kind != 'byte':
                return Err(unsupported(argument))
            input.append(byte(value.number))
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
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        let data: list[byte] = []
        for index in first..last:
            let item = bytes.items.get(index)
            if item.kind != 'byte':
                return Err(ConstantProblem { message: 'comptime UTF-8 decoding expects bytes' })
            data.append(byte(item.number))
        return Ok(string_value(encoding.from_utf8_lossy(data)))
