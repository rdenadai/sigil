    fn contract_text(self, text: string) -> string:
        let name = `.contract.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(name, text)
        return `@{name}`

    fn diagnostic_filename(self, filename: string) -> string:
        let entry = self.layouts.modules.get('$entry')
        if entry is CompileUnit and not filename.starts_with('<std>/'):
            return path.relative(filename, path.parent(entry.filename)) ?? filename
        return filename

    fn contract_location(self, token: Token) -> string:
        return `{self.diagnostic_filename(self.unit.filename)}:{token.line}:{token.column}`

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
        try self.contract_check(node, 'caller', 'caller', self.contract_caller)
        return Ok(false)

    fn enter_contract_condition(self, node: Node) -> string:
        let expression = self.source_text(node.token, node.children.get(1).token)
        let place = self.contract_location(node.token)
        let condition = node.children.get(0)
        if not self.contract_can_stop(condition):
            return ''
        return self.enter_contract_report(self.contract_text(`{expression}\n  --> {place}`))

    fn enter_contract_report(self, report: string) -> string:
        self.native_declarations.set('sigil_contract_enter', 'declare ptr @sigil_contract_enter(ptr)')
        self.native_declarations.set('sigil_contract_leave', 'declare void @sigil_contract_leave(ptr)')
        return self.output(`call ptr @sigil_contract_enter(ptr {report})`)

    fn leave_contract_condition(self, outer: string) -> None:
        if outer != '':
            self.lines.append(`    call void @sigil_contract_leave(ptr {outer})`)

    fn guard_contract(self, node: Node, holds: string, origin: string, blame: string, caller: string,
                      reason: string = '') -> Result[None, CodegenError]:
        let expression = self.source_text(node.token, node.children.get(1).token)
        let place = self.contract_location(node.token)
        self.native_declarations.set('sigil_contract_fail', 'declare void @sigil_contract_fail(ptr, ptr, ptr, ptr)')
        let label = self.next_label()
        self.lines.append(`    br i1 {holds}, label %requires_ok{label}, label %requires_failed{label}`)
        self.lines.append(`requires_failed{label}:`)
        let message = (reason != '' ? `: {reason}` :
            node.children.len() == 3 ? `: {try decode_text(node.children.get(2).value)}` : '')
        let report = self.contract_text(`{expression}{message}\n  --> {place}`)
        let origin_text = self.contract_text(origin)
        let blame_text = self.contract_text(blame)
        self.lines.append(`    call void @sigil_contract_fail(ptr {report}, ptr {origin_text}, ptr {caller}, ptr {blame_text})`)
        self.lines.append('    unreachable')
        self.lines.append(`requires_ok{label}:`)
        return Ok(None)

    fn contract_check(self, node: Node, origin: string, blame: string, caller: string) -> Result[None, CodegenError]:
        let outer = self.enter_contract_condition(node)
        let previous = self.current_measure
        self.current_measure := ''
        let holds = try self.condition(node.children.get(0))
        self.current_measure := previous
        self.leave_contract_condition(outer)
        # Keep evaluation of the condition, even if its last guard has
        # a proof. Every returning path must have discharged this clause.
        if self.unit.verified_arithmetic.contains(arithmetic_proof_site(node.token, 'contract', node.value)):
            return Ok(None)
        return self.guard_contract(node, holds, origin, blame, caller)

    # Task and generator factories must fail immediately, even if nobody
    # ever awaits the task or asks for the first item.
    fn factory_preconditions(self, signature: Signature, receiver: string) -> Result[None, CodegenError]:
        if not self.has_precondition(signature) and signature.measure_group == '':
            return Ok(None)
        self.contract_caller := self.take_contract_caller()
        if receiver != '':
            self.bind('self', Operand { kind: receiver, value: '%self' })
        let _ = self.bind_parameters(signature)
        if signature.measure_group != '':
            try self.prepare_recursive_measure(signature)
        else:
            for clause in signature.body:
                if clause.kind != 'ContractClause':
                    break
                try self.precondition(clause)
        self.release_temporaries(0)
        return Ok(None)

    fn deferred_body(self, signature: Signature) -> list[Node]:
        if not self.has_precondition(signature) and signature.measure_group == '':
            return signature.body
        let body: list[Node] = []
        for statement in signature.body:
            if statement.kind != 'ContractClause':
                body.append(statement)
        return body

    fn has_precondition(self, signature: Signature) -> bool:
        for node in signature.body:
            if node.kind != 'ContractClause':
                return false
            if node.value == 'requires':
                return true
        return false
