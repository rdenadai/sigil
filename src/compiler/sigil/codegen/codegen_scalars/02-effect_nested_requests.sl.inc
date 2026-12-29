    # A closed computation with a deterministic prefix can reconstruct its
    # suspended state from the entry point. Never repeat user calls, reads
    # of external state, cleanup, or previous resumptions. The initial pass
    # determines whether a conditional operation is reached at all.
    fn closed_nested_request(self, entry: Signature, reference: Node, early: list[Node]) -> bool:
        if (entry.parameters.len() != 0 or entry.measure_group != '' or entry.body.len() not in [1, 2] or
            entry.module_name != self.scope or entry.asynchronous):
            return false
        let initial = entry.body.get(0)
        if entry.body.len() == 1:
            if initial.kind != 'ReturnStatement' or initial.children.len() != 1:
                return false
        else:
            let last = entry.body.get(1)
            if (initial.kind != 'VariableDeclaration' or last.kind != 'ReturnStatement' or last.children.len() != 1 or
                last.children.get(0).kind != 'Identifier' or last.children.get(0).value != initial.value):
                return false
        let nested = initial.children.get(initial.children.len() - 1)
        if nested.kind != 'HandleExpression' or nested.children.len() != 2:
            return false
        let invocation = nested.children.get(0)
        if invocation.kind != 'CallExpression' or invocation.children.len() != 0:
            return false
        let inner = self.signatures.get(qualified(self.scope, invocation.value))
        if (inner is not Signature or inner.module_name != self.scope or inner.parameters.len() != 0 or
            inner.measure_group != '' or inner.generics.names.len() != 0 or inner.asynchronous or
            inner.body.len() not in [1, 2]):
            return false
        let start = inner.body.get(0)
        if start.kind not in ['VariableDeclaration', 'ReturnStatement'] or start.children.len() == 0:
            return false
        let request = start.children.get(start.children.len() - 1)
        if request.kind != 'PerformExpression':
            return false
        for index in 0..(request.children.len() - 1):
            if request.children.get(index).kind not in ['IntegerLiteral', 'BooleanLiteral', 'StringLiteral']:
                return false
        let handler = nested.children.get(1)
        let handled = handler.children.get(handler.children.len() - 2)
        let target = self.effect_key(reference)
        if (self.effect_key(handled) == target or
            self.effect_key(request.children.get(request.children.len() - 1)) != self.effect_key(handled)):
            return false
        if inner.body.len() == 2:
            let returned = inner.body.get(1)
            if returned.kind != 'ReturnStatement' or not self.closed_clause_tree(returned, target, false):
                return false
        let requests = self.count_effect_requests(handler.children, target)
        if requests != 1:
            return false
        let first = handler.children.get(0)
        let argument = self.nested_prefix_argument(first)
        if argument is Node:
            early.append(argument)
            return self.closed_clause_tree(self.replace_nested_operand(handler, argument), target, true)
        return self.closed_clause_tree(handler, target, true)

    fn closed_clause_tree(self, node: Node, target: string, allow_request: bool) -> bool:
        if node.kind == 'PerformExpression':
            return allow_request and node.children.len() == 1 and self.effect_key(node.children.get(0)) == target
        if node.kind == 'CallExpression':
            let called = self.signatures.get(qualified(self.scope, node.value))
            if node.value in ['int32', 'len']:
                if called is Signature:
                    return false
            else:
                # A call enclosing the request runs only after it returns.
                # Its argument expressions are themselves checked below.
                if not allow_request or self.count_effect_requests(node.children, target) != 1:
                    return false
                if node.value != 'print' and (called is not Signature or user_effects(called) or called.asynchronous):
                    return false
        else if node.kind == 'ClassMemberAccess':
            # Field projections on concrete record locals are loads.
            if node.children.len() != 1 or node.children.get(0).kind != 'Identifier':
                return false
            if self.global_slots.get(qualified(self.scope, node.value)) is StorageSlot:
                return false
        else if node.kind == 'Identifier':
            if self.global_slots.get(qualified(self.scope, node.value)) is StorageSlot:
                return false
        else if node.kind not in ['HandlerClause', 'OperationReference', 'OperationName', 'HandlerBindings', 'HandlerBinding',
                                  'ReturnStatement', 'ResumeExpression', 'AbortExpression', 'VariableDeclaration',
                                  'TypeAnnotation', 'IntegerLiteral', 'BooleanLiteral', 'StringLiteral', 'StringTemplate',
                                  'TemplateText', 'Parenthesized', 'TernaryExpression', 'MatchExpression', 'MatchArm',
                                  'MatchStatement', 'IntegerPattern', 'LiteralPattern', 'RangePattern', 'IdentifierPattern',
                                  'WildcardPattern', 'AssignmentExpression', 'BinaryExpression', 'ConditionalStatement',
                                  'LogicalExpression', 'SpreadExpression', 'NoneLiteral', 'CoalesceExpression', 'RecordLiteral', 'NamedArgument',
                                  'IfStatement', 'ElseStatement', 'Block', 'CastExpression', 'ListLiteral', 'TupleLiteral']:
            return false
        for child in node.children:
            if not self.closed_clause_tree(child, target, allow_request):
                return false
        return true

    fn nested_request_frame(self, key_value: string, callback: string, environment: string) -> string:
        let frame = self.entry_slot(EFFECT_HANDLER)
        let fields = [self.effect_handlers, key_value, callback, environment]
        for index in 0..fields.len():
            let address = self.output(`getelementptr inbounds {EFFECT_HANDLER}, ptr {frame}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {fields.get(index)}, ptr {address}`)
        return frame

    fn nested_request(self, node: Node, clause: Node, entry: Signature, operation: Signature,
                      reference: Node, early: list[Node]) -> Result[Operand, CodegenError]:
        let id = self.next_label()
        let code = encoding.hex(encoding.utf8(`{self.scope}:{entry.name}:{node.token.line}:{node.token.column}:{id}`))
        let label = `.sigil.nested.{code}`
        let key_value = self.effect_key(reference)
        let kind = entry.return_type
        let returned = self.layouts.llvm_type(kind)
        let payload = self.layouts.payload_type(operation.return_type)
        let start = self.managed_slots.len()
        let target = symbol(self.scope, entry.name)
        let saved = 'null'
        let resume_extra = ''
        let first_extra = ''
        if early.len() != 0:
            let operand = early.get(0)
            let argument = try self.expression(operand)
            saved := self.hold_temporary(Operand { ...argument, value: self.retain(argument), owned: true })
            target := `@{label}.closed`
            try self.closed_entry(entry, operand, target, argument.kind)
            first_extra := `, ptr {saved}`
            resume_extra := ', ptr %frame'
        let answer = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                    self.element_types, self.native_declarations, self.global_slots)
        let value = answer.output(`load {payload}, ptr %environment`)
        let owned = answer.retain(Operand { kind: operation.return_type, value: value })
        answer.lines.append(`    store {payload} {owned}, ptr %resumed`)
        answer.lines.append('    ret void')
        let header = `internal void @{label}.answer(ptr %environment, ptr %arguments, ptr %resumed)`
        self.native_declarations.set(`{label}.answer`, '\n'.join(answer.defined_function(header, answer.lines)))
        let resume_entry = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                          self.element_types, self.native_declarations, self.global_slots)
        resume_entry.effect_handlers := '%handlers'
        let supplied = resume_entry.entry_slot(payload)
        resume_entry.lines.append(`    store {payload} %answer, ptr {supplied}`)
        let handlers = resume_entry.nested_request_frame(key_value, `@{label}.answer`, supplied)
        let response = resume_entry.output(`call {returned} {target}(ptr {handlers}, ptr %signal{resume_extra})`)
        resume_entry.lines.append(`    ret {returned} {response}`)
        let callback = `@{label}.resume`
        let signature = `internal {returned} {callback}({payload} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(callback, '\n'.join(resume_entry.defined_function(signature, resume_entry.lines)))
        let stop = '.sigil.nested.stop'
        self.native_declarations.set(stop, '\n'.join([
            `define internal void @{stop}(ptr %signal, ptr %args, ptr %resumed) \{`, 'entry:',
            '    store ptr %signal, ptr %signal', '    ret void', '}']))
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let signal = self.effect_signal
        let frame = self.nested_request_frame(key_value, `@{stop}`, signal)
        let result_slot = self.entry_slot(returned)
        let initial = self.output(`call {returned} {target}(ptr {frame}, ptr {signal}{first_extra})`)
        let status = self.output(`load ptr, ptr {signal}`)
        let suspended = self.output(`icmp eq ptr {status}, {signal}`)
        self.lines.append(`    br i1 {suspended}, label %nested_pause{id}, label %nested_done{id}`)
        self.lines.append(`nested_done{id}:`)
        self.lines.append(`    store {returned} {initial}, ptr {result_slot}`)
        self.lines.append(`    br label %nested_join{id}`)
        self.lines.append(`nested_pause{id}:`)
        self.lines.append(`    store ptr null, ptr {signal}`)
        let used = self.entry_slot('i1')
        let resumption = EffectResumption { callback: callback, argument: operation.return_type, returned: kind,
            handlers: self.effect_handlers, signal: signal, original_used: used, frame: saved }
        let result = try self.emit_split_clause(label, clause, resumption, self.effect_handlers, operation, 'null')
        self.lines.append(`    store {returned} {result.value}, ptr {result_slot}`)
        self.lines.append(`    br label %nested_join{id}`)
        self.lines.append(`nested_join{id}:`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: kind, value: self.output(`load {returned}, ptr {result_slot}`), owned: self.needs_storage(kind) })

    # The leftmost operand of the first statement must run, even if a
    # short-circuit operator skips the request. Evaluate a closed call once
    # and pass the retained value to the probe and every resumed branch.
    fn nested_prefix_argument(self, node: Node) -> Option[Node]:
        if node.children.len() == 0:
            return None
        if node.kind == 'VariableDeclaration':
            return self.nested_prefix_argument(node.children.get(node.children.len() - 1))
        if node.kind in ['ReturnStatement', 'ResumeExpression', 'Parenthesized', 'NamedArgument', 'SpreadExpression',
                         'TupleLiteral', 'LogicalExpression', 'CoalesceExpression']:
            return self.nested_prefix_argument(node.children.get(0))
        if node.kind == 'BinaryExpression':
            if node.children.get(0).kind == 'IntegerLiteral':
                return self.nested_prefix_argument(node.children.get(1))
            return self.nested_prefix_argument(node.children.get(0))
        if node.kind != 'CallExpression':
            return None
        let called = self.signatures.get(qualified(self.scope, node.value))
        if (called is not Signature or called.module_name != self.scope or called.generics.names.len() != 0 or
            called.asynchronous or user_effects(called) or self.local_or_global(node.value) is StorageSlot):
            return None
        for argument in node.children:
            if argument.kind not in ['BooleanLiteral', 'IntegerLiteral', 'StringLiteral', 'StringTemplate']:
                return self.nested_prefix_argument(node.children.get(0))
            if argument.kind == 'StringTemplate':
                for item in argument.children:
                    if item.kind != 'TemplateText':
                        return None
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is Annotation and info.reference_module == self.scope and info.reference_name == node.value:
            return node
        return None

    fn replace_nested_operand(self, node: Node, operand: Node) -> Node:
        if node.kind == 'CallExpression' and node.token == operand.token and node.value == operand.value:
            return Node('Identifier', '@effect.prefix', node.token, [])
        let children: list[Node] = []
        for child in node.children:
            children.append(self.replace_nested_operand(child, operand))
        return Node(node.kind, node.value, node.token, children)

    fn closed_entry(self, entry: Signature, argument: Node, target: string, kind: string) -> Result[None, CodegenError]:
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.effect_handlers := '%handlers'
        emitter.effect_signal := '%signal'
        emitter.effect_returns := true
        emitter.returns := entry.return_type
        let placeholder = '@effect.prefix'
        emitter.values.set(placeholder, StorageSlot { kind: kind, address: '%saved' })
        let id = key('Identifier', argument.token, placeholder)
        emitter.kinds.set(id, Annotation { kind: 'Identifier', value: placeholder, token: argument.token, inferred: kind })
        let body: list[Node] = []
        for statement in entry.body:
            body.append(self.replace_nested_operand(statement, argument))
        let emitted = emitter.block(body, scoped=false)
        let _ = emitter.kinds.remove(id)
        if not (try emitted):
            return Err(unsupported(argument))
        let result = self.layouts.llvm_type(entry.return_type)
        let header = `internal {result} {target}(ptr %handlers, ptr %signal, ptr %saved)`
        self.native_declarations.set(target, '\n'.join(emitter.defined_function(header, emitter.lines)))
        return Ok(None)
