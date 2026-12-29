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
        if requests == 2:
            return self.closed_request_pair(handler, target)
        if requests != 1:
            return false
        let first = handler.children.get(0)
        let argument = self.nested_prefix_argument(first)
        if argument is Node:
            early.append(argument)
            return self.closed_clause_tree(self.replace_nested_operand(handler, argument), target, true)
        return self.closed_clause_tree(handler, target, true)

    fn closed_clause_tree(self, node: Node, target: string, allow_request: bool, terminal: bool = false, in_loop: bool = false) -> bool:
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
                if in_loop or not allow_request or (not terminal and self.count_effect_requests(node.children, target) != 1):
                    return false
                if node.value != 'print':
                    if called is Signature:
                        if user_effects(called) or called.asynchronous:
                            return false
                    else if self.layouts.object_layout(self.node_kind(node)) is not LoweredClass:
                        return false
        else if node.kind == 'ClassMemberAccess':
            # Field projections on concrete record locals are loads.
            if node.children.len() == 0:
                return true
            if node.children.len() != 1 or node.children.get(0).kind not in ['Identifier', 'ClassMemberAccess']:
                return false
            if self.global_slots.get(qualified(self.scope, node.value)) is StorageSlot:
                return false
        else if node.kind == 'Identifier':
            if self.global_slots.get(qualified(self.scope, node.value)) is StorageSlot:
                return false
        else if node.kind == 'ForStatement':
            if not self.single_request_range(node, target):
                return false
        else if node.kind not in ['ForBindings', 'RangeExpression', 'HandlerClause', 'OperationReference', 'OperationName', 'HandlerBindings', 'HandlerBinding',
                                  'ReturnStatement', 'ResumeExpression', 'AbortExpression', 'VariableDeclaration',
                                  'TypeAnnotation', 'IntegerLiteral', 'BooleanLiteral', 'StringLiteral', 'StringTemplate',
                                  'TemplateText', 'Parenthesized', 'TernaryExpression', 'MatchExpression', 'MatchArm',
                                  'MatchStatement', 'IntegerPattern', 'LiteralPattern', 'RangePattern', 'IdentifierPattern',
                                  'WildcardPattern', 'AssignmentExpression', 'BinaryExpression', 'ConditionalStatement',
                                  'LogicalExpression', 'SpreadExpression', 'NoneLiteral', 'CoalesceExpression', 'RecordLiteral', 'NamedArgument',
                                  'IfStatement', 'ElseStatement', 'Block', 'CastExpression', 'ListLiteral', 'TupleLiteral']:
            return false
        # In an alternative arm that cannot perform, or after the last
        # request in a returning branch, no further prefix is reconstructed.
        let has_arm = node.kind in ['MatchExpression', 'MatchStatement'] and self.count_effect_requests(node.children, target) == 1
        let finishes = terminal or (node.kind == 'ReturnStatement' and self.count_effect_requests(node.children, target) == 0)
        for child in node.children:
            let alternate = (has_arm and child.kind == 'MatchArm' and child.children.len() == 2 and
                             self.count_effect_requests(child.children, target) == 0)
            if not self.closed_clause_tree(child, target, allow_request, terminal=finishes or alternate,
                                           in_loop=in_loop or node.kind == 'ForStatement'):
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
        if self.count_effect_requests(entry.body, key_value) == 2:
            try self.nested_pair_resumption(resume_entry, label, entry, clause, operation, key_value, supplied)
        else:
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

    # A literal range visits each integer at most once. Only a request
    # guarded by equality with one such integer can use a single answer.
    fn single_request_range(self, loop_node: Node, target: string) -> bool:
        let variables = loop_node.children.get(0).children
        let iterable = loop_node.children.get(1)
        if (variables.len() != 1 or variables.get(0).kind != 'IdentifierPattern' or iterable.kind != 'RangeExpression' or
            iterable.children.len() != 2 or iterable.children.get(0).kind != 'IntegerLiteral' or
            iterable.children.get(1).kind != 'IntegerLiteral'):
            return false
        let index = variables.get(0).value
        let body = loop_node.children.get(2).children
        if self.effect_factory_binding_written(body, index):
            return false
        for statement in body:
            if self.count_effect_requests([statement], target) == 0:
                continue
            if statement.kind == 'ConditionalStatement':
                let branch = statement.children.get(0)
                return (self.literal_index_test(branch.children.get(0), index) and
                        self.count_effect_requests(branch.children.get(1).children, target) == 1)
            if statement.kind != 'VariableDeclaration':
                return false
            let value = statement.children.get(statement.children.len() - 1)
            if value.kind != 'MatchExpression' or value.children.get(0).kind != 'Identifier' or value.children.get(0).value != index:
                return false
            for position in 1..value.children.len():
                let arm = value.children.get(position)
                if self.count_effect_requests([arm.children.get(arm.children.len() - 1)], target) == 1:
                    let pattern = arm.children.get(0)
                    return (pattern.kind == 'IntegerLiteral' or
                            (pattern.kind == 'IdentifierPattern' and arm.children.len() == 3 and
                             self.literal_index_test(arm.children.get(1), pattern.value)))
        return false

    fn literal_index_test(self, condition: Node, name: string) -> bool:
        return (condition.kind == 'LogicalExpression' and condition.value == '==' and
                condition.children.get(0).kind == 'Identifier' and condition.children.get(0).value == name and
                condition.children.get(1).kind == 'IntegerLiteral')

    # For two successive requests, only the suffix enclosing the second
    # request can run a user call. In particular the first answer cannot
    # trigger output that a second resume would repeat.
    fn closed_request_pair(self, handler: Node, target: string) -> bool:
        let body_count = handler.children.len() - 2
        if body_count == 1:
            let returned = handler.children.get(0)
            if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                return false
            let action = returned.children.get(0)
            if action.kind != 'ResumeExpression':
                return false
            let call = action.children.get(0)
            if call.kind != 'CallExpression' or call.children.len() != 2:
                return false
            let callee = self.signatures.get(qualified(self.scope, call.value))
            if callee is not Signature or user_effects(callee) or callee.asynchronous:
                return false
            let first = call.children.get(0)
            return (first.kind == 'PerformExpression' and self.closed_clause_tree(first, target, true) and
                    self.closed_clause_tree(call.children.get(1), target, true))
        if body_count != 3 or handler.children.get(2).kind != 'ReturnStatement':
            return false
        for index in 0..2:
            let statement = handler.children.get(index)
            if (statement.kind != 'VariableDeclaration' or self.count_effect_requests([statement], target) != 1 or
                not self.closed_clause_tree(statement, target, true, in_loop=true)):
                return false
        return self.closed_clause_tree(handler.children.get(2), target, true)

    # Each branch owns a cursor. The first attempt stops if another
    # request arrives. Its continuation borrows both answers until the
    # resumed call returns, acquiring a fresh reference on every read.
    fn nested_pair_resumption(self, first: ScalarFunction, label: string, entry: Signature, clause: Node,
                               operation: Signature, key_value: string, supplied: string) -> Result[None, CodegenError]:
        let captures: set[string] = {}
        self.collect_lambda_captures(clause, {}, captures)
        if captures.len() != 0:
            return Err(unsupported(clause))
        let target = symbol(self.scope, entry.name)
        let payload = self.layouts.payload_type(operation.return_type)
        let returned = self.layouts.llvm_type(entry.return_type)
        let responder = `@{label}.pair`
        self.native_declarations.set(responder, '\n'.join([
            `define internal void {responder}(ptr %env, ptr %args, ptr %result) \{`, 'entry:',
            '    %cursor = load ptr, ptr %env',
            '    %next = getelementptr inbounds ptr, ptr %cursor, i64 1',
            '    store ptr %next, ptr %env',
            '    %address = load ptr, ptr %cursor',
            '    %available = icmp ne ptr %address, null',
            '    br i1 %available, label %send, label %pause',
            'send:', `    call void @{label}.answer(ptr %address, ptr %args, ptr %result)`, '    ret void',
            'pause:', '    %signal = load ptr, ptr %next', '    store ptr %signal, ptr %signal', '    ret void', '}']))
        let second = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                    self.element_types, self.native_declarations, self.global_slots)
        second.effect_handlers := '%handlers'
        let answer = second.entry_slot(payload)
        second.lines.append(`    store {payload} %answer, ptr {answer}`)
        let handlers = second.nested_pair_frame(key_value, responder, '%frame', answer)
        let completed = second.output(`call {returned} {target}(ptr {handlers}, ptr %signal)`)
        second.lines.append(`    ret {returned} {completed}`)
        let callback = `@{label}.next`
        let signature = `internal {returned} {callback}({payload} %answer, ptr %handlers, ptr %signal, ptr %frame)`
        self.native_declarations.set(callback, '\n'.join(second.defined_function(signature, second.lines)))
        let initial = first.nested_pair_frame(key_value, responder, supplied, 'null')
        let response = first.output(`call {returned} {target}(ptr {initial}, ptr %signal)`)
        let status = first.output('load ptr, ptr %signal')
        let paused = first.output(`icmp eq ptr {status}, %signal`)
        first.lines.append(`    br i1 {paused}, label %next, label %end`)
        first.lines.append('end:')
        first.lines.append(`    ret {returned} {response}`)
        first.lines.append('next:')
        first.lines.append('    store ptr null, ptr %signal')
        let resumption = EffectResumption { callback: callback, argument: operation.return_type, returned: entry.return_type,
            handlers: '%handlers', signal: '%signal', original_used: first.entry_slot('i1'), frame: supplied }
        let result = try first.emit_split_clause(`{label}.step`, clause, resumption, '%handlers', operation, 'null')
        first.lines.append(`    ret {returned} {result.value}`)
        return Ok(None)

    fn nested_pair_frame(self, key_value: string, response: string, first: string, second: string) -> string:
        let answers = self.entry_slot('[3 x ptr]')
        let values = [first, second, '%signal']
        for index in 0..values.len():
            let address = self.output(`getelementptr inbounds [3 x ptr], ptr {answers}, i32 0, i32 {index}`)
            self.lines.append(`    store ptr {values.get(index)}, ptr {address}`)
        let cursor = self.entry_slot('ptr')
        self.lines.append(`    store ptr {answers}, ptr {cursor}`)
        return self.nested_request_frame(key_value, response, cursor)
