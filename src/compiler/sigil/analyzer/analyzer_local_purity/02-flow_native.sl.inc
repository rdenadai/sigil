    # Match the standard library's declared pure natives by their Sigil
    # identity. The same C primitive can back different library operations.
    fn pure_native(self, module_name: string, name: string) -> bool:
        if module_name == 'std.data.collections':
            return name in ['clone_of', 'hash_of', 'index_error', 'item_held_once', 'list_held_once',
                            'object_held_once', 'popcount', 'secret_hash_of', 'values_equal']
        if module_name == 'std.data.collections.queues':
            return name in ['can_heapify', 'index_error']
        if module_name == 'std.files.digest':
            return name in ['checksum', 'digest_of', 'equal_bytes', 'signed']
        if module_name == 'std.files.io':
            return name in ['buffer_clear', 'buffer_content', 'buffer_lines', 'buffer_new', 'buffer_read',
                            'buffer_read_bytes', 'buffer_read_exact', 'buffer_read_line', 'buffer_read_text',
                            'buffer_size', 'buffer_text', 'buffer_write', 'buffer_write_bytes',
                            'buffer_write_line']
        if module_name == 'std.formats.binary':
            return name in ['append_bytes', 'float_bits', 'float_of', 'part_of']
        if module_name == 'std.formats.csv':
            return name in ['text_between']
        if module_name == 'std.formats.document':
            return name in ['variant_at']
        if module_name == 'std.formats.encoding':
            return name in ['base64_bytes', 'base64_text', 'from_utf8_lossy', 'hex', 'hex_bytes', 'utf8', 'utf8_len',
                            'utf8_text']
        if module_name == 'std.formats.regex':
            return name in ['compile_program', 'group_named', 'group_numbered', 'matches', 'parse_program',
                            'part', 'places', 'replaced']
        if module_name == 'std.language.weak':
            return name in ['identity_of']
        if module_name == 'std.numbers.linalg':
            return name in ['closest', 'length_of', 'narrowed', 'product_of', 'rows_of', 'solved']
        if module_name == 'std.numbers.math':
            return name in ['acos', 'asin', 'atan', 'atan2', 'cbrt', 'ceil', 'cos', 'exp', 'floor', 'hypot',
                            'log', 'log10', 'log2', 'pow', 'round', 'sin', 'sqrt', 'tan', 'trunc']
        if module_name == 'std.numbers.matrix':
            return name in ['choose', 'close', 'combine', 'compare', 'create', 'fill', 'flat', 'identity',
                            'join', 'nest', 'pair', 'product', 'sequence', 'spaced', 'test']
        if module_name == 'std.numbers.stats':
            return name in ['sorted_quantile']
        return false

    fn scan_native(self, frame: Frame, node: Node, module_name: string, target: string, routine: Signature,
                   values: list[int64]) -> int64:
        let name = routine.name
        let call = `calls '{name}'`
        if routine.c_import_name != '':
            if routine.finish_parameter != '':
                for index in 0..routine.parameters.len():
                    if index < values.len() and routine.parameters.get(index).value == routine.finish_parameter:
                        self.flow.write(frame, values.get(index), self.reason(node, module_name, `{call}, which finishes it`))
            if routine.blocking:
                frame.facts.add(Fact { kind: 'Blocking' }, self.reason(node, module_name, `{call}, a C function that can block`))
            else if not routine.pure:
                let suffix = '`& {}`'
                let why = self.reason(node, module_name, `{call}, a C function that is not declared with {suffix}`)
                let help = `If '{name}' has no effects, end its import with {suffix}`
                frame.facts.add(Fact { kind: 'External' }, Cause { ...why, help: help })
        else if routine.blocking:
            frame.facts.add(Fact { kind: 'Blocking' }, self.reason(node, module_name, `{call}, which can block`))
        else if not self.pure_native(target, name):
            let site = self.reason(node, module_name, `{call}, which works outside of the program`)
            frame.facts.add(Fact { kind: 'External' }, site)
            self.flow.leak(frame, values, self.reason(node, module_name, `gives it to '{name}', which can change it`))
        else if values.len() > 0 and ((target == 'std.files.io' and name not in ['buffer_text', 'buffer_content', 'buffer_size']) or
                target == 'std.formats.binary' and name == 'append_bytes'):
            self.flow.write(frame, values.get(0), self.reason(node, module_name, call))
        return self.flow.arena.make(fresh=self.flow.step)
