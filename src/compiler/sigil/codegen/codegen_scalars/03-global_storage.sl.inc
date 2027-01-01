    fn receiver_slot(self, node: Node) -> Option[StorageSlot]:
        let slot = self.local_or_global(node.value)
        if slot is StorageSlot:
            return slot
        return self.referenced_global(Node('ImportedReceiver', node.value, node.token, []))

    fn assignment_slot(self, target: Node) -> Option[StorageSlot]:
        if target.kind == 'Identifier':
            let lexical = self.local_or_global(target.value)
            if lexical is StorageSlot:
                return lexical
        let info = self.kinds.get(key(target.kind, target.token, target.value))
        if info is Annotation and info.reference_module not in ['@static-chain', '@static-target'] and info.variant != '@module-target':
            return self.referenced_global(target)
        return None

    fn static_selector(self, node: Node) -> Option[Node]:
        let member = node
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let info = self.kinds.get(key(member.kind, member.token, member.value))
            if info is Annotation and info.reference_module in ['@static-storage', '@module-storage']:
                return member.children.get(0)
            member := member.children.get(0)
        return None

    fn lower_globals(self, nodes: list[Node], initializer: string) -> Result[list[string], CodegenError]:
        for node in nodes:
            if node.kind == 'SpecializationRegistrations':
                let target = symbol(self.scope, node.value)
                self.lines.append(`    call void {target}.registrations()`)
                continue
            if node.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
                try self.destructure(node, module_scope=true)
                continue
            if executable_module_statement(node) or node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.value == '_':
                let _ = try self.statement(node)
                continue
            let storage = self.global_slots.get(qualified(self.scope, node.value))
            if storage is not StorageSlot:
                return Err(unsupported(node))
            let first = node.children.get(0)
            let annotated = first.kind == 'TypeAnnotation'
            if annotated and node.children.len() == 1:
                if storage.kind == 'string':
                    let empty = self.literal_text('')
                    self.lines.append(`    store ptr {empty.value}, ptr {storage.address}`)
                continue
            let child = annotated ? node.children.get(1) : first
            let operand = try self.expression(child)
            let value = self.retain(try self.convert(operand, storage.kind, child))
            self.lines.append(`    store {self.layouts.payload_type(storage.kind)} {value}, ptr {storage.address}`)
        self.lines.append('    ret void')
        return Ok(self.defined_function(`void {initializer}()`, self.lines))

    fn release_function_values(self) -> None:
        self.unwind(0)
        if self.entry:
            for slot in self.global_slots.values():
                if self.needs_storage(slot.kind):
                    self.release_slot(slot)

    fn source_text(self, token: Token, end: Token) -> string:
        let lines: list[string] = []
        for line in token.line..=end.line:
            let content = self.unit.source.get(line - 1)
            let start = line == token.line ? token.column - 1 : 0
            let stop = line == end.line ? end.end_column - 1 : content.len()
            lines.append(content.slice(start, stop).trim())
        return ' '.join(lines)

    fn assertion_message(self, token: Token, end: Token) -> string:
        let filename = self.diagnostic_filename(self.unit.filename)
        if self.layouts.testing:
            let directory = match path.absolute('.'):
                Ok(cwd) => cwd
                Err(_) => ''
            let relative = path.relative(self.unit.filename, directory)
            filename := relative is string and relative != '..' and not relative.starts_with('../') ? relative : self.unit.filename
        let text = `{self.source_text(token, end)}\n  --> {filename}:{token.line}:{token.column}`
        let message = `.assert.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(message, text)
        return message

    fn assertion(self, node: Node) -> Result[bool, CodegenError]:
        let message = self.assertion_message(node.token, node.children.get(1).token)
        let condition = try self.condition(node.children.get(0))
        if self.unit.verified_arithmetic.contains(arithmetic_proof_site(node.token, 'assert', 'holds')):
            return Ok(false)
        let label = self.next_label()
        self.lines.append(`    br i1 {condition}, label %assert_ready{label}, label %assert_failed{label}`)
        self.lines.append(`assert_failed{label}:`)
        self.lines.append(`    call void @sigil_assert_fail(ptr @{message})`)
        self.lines.append('    unreachable')
        self.lines.append(`assert_ready{label}:`)
        return Ok(false)

    fn defined_function(self, header: string, body: list[string]) -> list[string]:
        let instructions = [`define {header} \{`, 'entry:']
        for allocation in self.allocations:
            instructions.append(allocation)
        for instruction in body:
            instructions.append(instruction)
        instructions.append('}')
        return instructions
