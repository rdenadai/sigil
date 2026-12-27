    fn contract_text(self, text: string) -> string:
        let name = `.contract.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(name, text)
        return `@{name}`

    fn contract_location(self, token: Token) -> string:
        let filename = self.unit.filename
        let entry = self.layouts.modules.get('$entry')
        if entry is CompileUnit and not filename.starts_with('<std>/'):
            filename := path.relative(filename, path.parent(entry.filename)) ?? filename
        return `{filename}:{token.line}:{token.column}`

    fn mark_contract_call(self, node: Node) -> None:
        let place = self.contract_text(self.contract_location(node.token))
        self.pass_contract_caller(place)

    fn pass_contract_caller(self, place: string) -> None:
        self.native_declarations.set('sigil_contract_call', 'declare void @sigil_contract_call(ptr)')
        self.lines.append(`    call void @sigil_contract_call(ptr {place})`)

    fn take_contract_caller(self) -> string:
        self.native_declarations.set('sigil_contract_take_call', 'declare ptr @sigil_contract_take_call()')
        return self.output('call ptr @sigil_contract_take_call()')

    fn contract_can_stop(self, node: Node) -> bool:
        if node.kind in ['Identifier', 'IntegerLiteral', 'FloatLiteral', 'ByteLiteral',
                         'CharLiteral', 'BooleanLiteral', 'StringLiteral']:
            return false
        let comparison = node.kind in ['BinaryExpression', 'LogicalExpression'] and node.token.kind in [
            '==', '!=', '<', '>', '<=', '>=', 'IS', 'AND', 'OR']
        let logical_not = node.kind == 'UnaryExpression' and node.token.kind == 'NOT'
        if not (comparison or logical_not or node.kind in ['Parenthesized', 'TernaryExpression']):
            return true
        for child in node.children:
            if self.contract_can_stop(child):
                return true
        return false

    fn precondition(self, node: Node) -> Result[bool, CodegenError]:
        if node.value != 'requires':
            return Err(unsupported(node))
        let viewport = node.children.get(1).token
        let first = node.token.line
        let text: list[string] = []
        for line in first..viewport.line + 1:
            let source = self.unit.source.get(line - 1)
            let start = line == first ? node.token.column - 1 : 0
            let end = line == viewport.line ? viewport.end_column - 1 : source.len()
            text.append(source.slice(start, end).trim())
        let expression = ' '.join(text)
        let place = self.contract_location(node.token)
        let condition = node.children.get(0)
        let outer = ''
        if self.contract_can_stop(condition):
            let inside = self.contract_text(`{expression}\n  --> {place}`)
            self.native_declarations.set('sigil_contract_enter', 'declare ptr @sigil_contract_enter(ptr)')
            self.native_declarations.set('sigil_contract_leave', 'declare void @sigil_contract_leave(ptr)')
            outer := self.output(`call ptr @sigil_contract_enter(ptr {inside})`)
        let holds = try self.condition(condition)
        if outer != '':
            self.lines.append(`    call void @sigil_contract_leave(ptr {outer})`)
        self.native_declarations.set('sigil_contract_fail', 'declare void @sigil_contract_fail(ptr, ptr, ptr, ptr)')
        let label = self.next_label()
        self.lines.append(`    br i1 {holds}, label %requires_ok{label}, label %requires_failed{label}`)
        self.lines.append(`requires_failed{label}:`)
        let message = node.children.len() == 3 ? `: {try decode_text(node.children.get(2).value)}` : ''
        let report = self.contract_text(`{expression}{message}\n  --> {place}`)
        let caller = self.contract_text('caller')
        self.lines.append(`    call void @sigil_contract_fail(ptr {report}, ptr {caller}, ptr {self.contract_caller}, ptr {caller})`)
        self.lines.append('    unreachable')
        self.lines.append(`requires_ok{label}:`)
        return Ok(false)

    fn has_precondition(self, signature: Signature) -> bool:
        for node in signature.body:
            if node.kind != 'ContractClause':
                return false
            if node.value == 'requires':
                return true
        return false
