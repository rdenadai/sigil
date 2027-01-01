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
        if self.variable_request_count(handler):
            return self.closed_clause_tree(handler, target, true)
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
        else if node.kind == 'LoopStatement':
            if not allow_request or self.count_effect_requests(node.children, target) != 1:
                return false
        else if node.kind == 'ForStatement':
            if not self.single_request_range(node, target):
                return false
        else if node.kind not in ['Condition', 'ForBindings', 'RangeExpression', 'HandlerClause', 'OperationReference', 'OperationName', 'HandlerBindings', 'HandlerBinding',
                                  'ReturnStatement', 'ResumeExpression', 'AbortExpression', 'VariableDeclaration',
                                  'TypeAnnotation', 'IntegerLiteral', 'BooleanLiteral', 'StringLiteral', 'StringTemplate',
                                  'TemplateText', 'Parenthesized', 'TernaryExpression', 'MatchExpression', 'MatchArm',
                                  'MatchStatement', 'IntegerPattern', 'LiteralPattern', 'RangePattern', 'IdentifierPattern',
                                  'WildcardPattern', 'AssignmentExpression', 'BinaryExpression', 'ConditionalStatement',
                                  'LogicalExpression', 'SpreadExpression', 'NoneLiteral', 'CoalesceExpression', 'RecordLiteral', 'NamedArgument',
                                  'IfStatement', 'ElseStatement', 'Block', 'CastExpression', 'ListLiteral', 'ArrayLiteral', 'TupleLiteral']:
            return false
        # In an alternative arm that cannot perform, or after the last
        # request in a returning branch, no further prefix is reconstructed.
        let has_arm = node.kind in ['MatchExpression', 'MatchStatement'] and self.count_effect_requests(node.children, target) == 1
        let finishes = terminal or (node.kind == 'ReturnStatement' and self.count_effect_requests(node.children, target) == 0)
        for child in node.children:
            let alternate = (has_arm and child.kind == 'MatchArm' and child.children.len() == 2 and
                             self.count_effect_requests(child.children, target) == 0)
            if not self.closed_clause_tree(child, target, allow_request, terminal=finishes or alternate,
                                           in_loop=in_loop or node.kind in ['ForStatement', 'LoopStatement']):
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
        if self.count_effect_requests(entry.body, key_value) == 2 or self.variable_request_count(entry.body.get(0)):
            try self.nested_sequence(resume_entry, label, entry, clause, operation, key_value, supplied)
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

    fn variable_request_count(self, node: Node) -> bool:
        if node.kind == 'LoopStatement':
            return true
        for child in node.children:
            if self.variable_request_count(child):
                return true
        return false

    # Keep an immutable chain of answers owned by the active resume calls.
    # The cursor lives in the newest frame only, so sibling branches always
    # start at the first answer. All pointers are borrowed synchronously.
    fn nested_sequence(self, emitter: ScalarFunction, label: string, entry: Signature, clause: Node,
                       operation: Signature, key_value: string, supplied: string) -> Result[None, CodegenError]:
        let captures: set[string] = {}
        self.collect_lambda_captures(clause, {}, captures)
        if captures.len() != 0:
            return Err(unsupported(clause))
        let target = symbol(self.scope, entry.name)
        let returned = self.layouts.llvm_type(entry.return_type)
        let responder = `@{label}.sequence`
        let shape = '{ ptr, ptr, ptr, i64, i64 }'
        self.native_declarations.set(responder, '\n'.join([
            `define internal void {responder}(ptr %env, ptr %args, ptr %result) \{`, 'entry:',
            `    %size = getelementptr inbounds {shape}, ptr %env, i32 0, i32 3`,
            `    %cursor = getelementptr inbounds {shape}, ptr %env, i32 0, i32 4`,
            '    %count = load i64, ptr %size', '    %index = load i64, ptr %cursor',
            '    %available = icmp ult i64 %index, %count',
            '    br i1 %available, label %read, label %pause',
            'read:', '    %next = add i64 %index, 1', '    store i64 %next, ptr %cursor',
            '    %distance = sub i64 %count, %next', '    br label %seek',
            'seek:', '    %frame = phi ptr [ %env, %read ], [ %previous, %step ]',
            '    %left = phi i64 [ %distance, %read ], [ %decremented, %step ]',
            '    %found = icmp eq i64 %left, 0', '    br i1 %found, label %send, label %step',
            'step:', '    %previous = load ptr, ptr %frame', '    %decremented = sub i64 %left, 1',
            '    br label %seek',
            'send:', `    %slot = getelementptr inbounds {shape}, ptr %frame, i32 0, i32 1`,
            '    %address = load ptr, ptr %slot',
            `    call void @{label}.answer(ptr %address, ptr %args, ptr %result)`, '    ret void',
            'pause:', `    %signal_slot = getelementptr inbounds {shape}, ptr %env, i32 0, i32 2`,
            '    %signal = load ptr, ptr %signal_slot', '    store ptr %signal, ptr %signal', '    ret void', '}']))
        emitter.lines.append('    call void @sigil_stack_watch()')
        let frame = emitter.entry_slot(shape)
        let parent = emitter.output('icmp ne ptr %frame, null')
        emitter.lines.append(`    br i1 {parent}, label %inherit, label %initial`)
        emitter.lines.append('inherit:')
        let address = emitter.output(`getelementptr inbounds {shape}, ptr %frame, i32 0, i32 3`)
        let previous = emitter.output(`load i64, ptr {address}`)
        let next = emitter.output(`add i64 {previous}, 1`)
        emitter.lines.append('    br label %prepare')
        emitter.lines.append('initial:')
        emitter.lines.append('    br label %prepare')
        emitter.lines.append('prepare:')
        let count = emitter.output(`phi i64 [ 1, %initial ], [ {next}, %inherit ]`)
        let fields = ['ptr %frame', `ptr {supplied}`, 'ptr %signal', `i64 {count}`, 'i64 0']
        for index in 0..fields.len():
            let field = emitter.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 {index}`)
            emitter.lines.append(`    store {fields.get(index)}, ptr {field}`)
        let handlers = emitter.nested_request_frame(key_value, responder, frame)
        let response = emitter.output(`call {returned} {target}(ptr {handlers}, ptr %signal)`)
        let status = emitter.output('load ptr, ptr %signal')
        let paused = emitter.output(`icmp eq ptr {status}, %signal`)
        emitter.lines.append(`    br i1 {paused}, label %next, label %end`)
        emitter.lines.append('end:')
        emitter.lines.append(`    ret {returned} {response}`)
        emitter.lines.append('next:')
        emitter.lines.append('    store ptr null, ptr %signal')
        let used = emitter.entry_slot('i1')
        let args = `ptr %handlers, ptr %handlers, ptr %signal, ptr {used}, ptr {frame}, ptr null`
        let result = emitter.output(`call {returned} @{label}.clause({args})`)
        emitter.lines.append(`    ret {returned} {result}`)
        return Ok(None)

    # An immediate request in a known callback needs no captured inputs.
    # Keep a pure scalar suffix at the site of each inner resume. Any
    # intervening outer request still uses the ordinary suspension frame.
    fn terminal_handler_body(self, statements: list[Node], routine: Signature, subject: Node,
                             placeholders: Option[list[string]] = None) -> list[Node]:
        if statements.len() > 1 and placeholders is list[string] and routine.measure_group == '' and not routine.asynchronous:
            return self.shared_range_suffix(statements, routine, subject, placeholders)
        if statements.len() != 1 or routine.measure_group != '' or routine.asynchronous:
            return statements
        let returned = statements.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return statements
        let nested = returned.children.get(0)
        if nested.kind != 'HandleExpression' or nested.children.len() != 2:
            return statements
        let call = nested.children.get(0)
        let clause = nested.children.get(1)
        let count = clause.children.len() - 2
        if placeholders is list[string] and count >= 3 and call.kind == 'CallExpression':
            let repeated = self.repeated_callback_requests(routine, subject, call, clause, placeholders)
            if repeated.len() != 0:
                return repeated
        if (call.kind == 'CallExpression' and count == 2 and clause.children.get(count + 1).children.len() == 0 and
            clause.children.get(0).kind == 'ForStatement' and clause.children.get(1).kind == 'ReturnStatement'):
            let captured = self.forward_print_capture(routine, call, clause, returned)
            if captured.len() > 0:
                return captured
        if (call.kind != 'CallExpression' or call.children.len() != 0 or clause.children.get(count + 1).children.len() != 0 or
            count < 1 or clause.children.get(count - 1).kind not in ['ReturnStatement', 'ResumeExpression', 'ConditionalStatement', 'TryStatement']):
            return statements
        let invoked = call.value
        let position = routine.parameter_index(call.value)
        if position >= 0:
            let supplied: list[Node] = []
            for argument in subject.children:
                if argument.kind != 'TypeArguments':
                    supplied.append(argument)
            if supplied.len() != routine.parameters.len() or supplied.get(position).kind != 'Identifier':
                return statements
            invoked := supplied.get(position).value
            if self.local_or_global(invoked) is StorageSlot:
                return statements
        let source = self.signatures.get(qualified(self.scope, invoked))
        if (source is not Signature or source.parameters.len() != 0 or source.asynchronous or
            source.measure_group != '' or source.body.len() == 0 or source.generics.names.len() != 0):
            return statements
        if position >= 0 and source.module_name == self.scope and source.return_type == routine.return_type:
            let inline = self.resume_delegated_request(routine, source, clause)
            if inline.len() != 0:
                return inline
        let final_action = clause.children.get(count - 1)
        if count == 1 and final_action.kind == 'TryStatement' and source.return_type == routine.return_type:
            let expanded = self.forward_result_try(source, clause, routine)
            if expanded is Node:
                return [expanded]
        if final_action.kind == 'ConditionalStatement':
            if count != 1 or source.body.len() != 1 or source.return_type != routine.return_type:
                return statements
            let complete = source.body.get(0)
            if complete.kind != 'ReturnStatement' or complete.children.len() != 1:
                return statements
            let operand = complete.children.get(0)
            let start = operand
            if operand.kind == 'BinaryExpression' and operand.children.get(1).kind == 'IntegerLiteral' and self.suspension_value(source.return_type):
                start := operand.children.get(0)
            if (start.kind != 'PerformExpression' or start.children.len() != 1 or
                self.effect_key(start.children.get(0)) != self.effect_key(clause.children.get(count))):
                return statements
            let choice = self.terminal_branch_resumes(final_action, start, operand)
            if choice is Node:
                return [choice]
            return statements
        if final_action.kind != 'ReturnStatement':
            return statements
        let request = source.body.get(0)
        if count == 3 and source.body.len() == 3 and request.kind == 'PerformExpression' and source.return_type == routine.return_type:
            let short = self.forwarded_discarded_request(source, clause)
            if short.len() > 0:
                return short
        if placeholders is list[string] and source.body.len() == 1 and source.return_type == routine.return_type:
            let scoped = self.scoped_terminal_request(routine, request, clause, placeholders)
            if scoped.len() > 0:
                return scoped
        if request.kind == 'VariableDeclaration' and source.return_type == routine.return_type:
            if count == 2 and placeholders is list[string]:
                let selected = self.forward_match_result(source, clause, placeholders)
                if selected.len() > 0:
                    return selected
            if placeholders is list[string] and count >= 3:
                let once = self.forward_break_resume(source, clause, returned, placeholders)
                if once.len() > 0:
                    return once
            if (source.body.len() == 3 and source.body.get(1).kind == 'CallExpression' and
                count in [3, 4] and clause.children.get(0).kind == 'VariableDeclaration'):
                return self.forward_print_scope(source, clause, returned)
            if (placeholders is list[string] and source.body.len() == 2 and count == 3 and
                clause.children.get(0).kind == 'VariableDeclaration' and
                routine.parameter_index(clause.children.get(0).value) < 0 and clause.children.get(1).kind in ['ForStatement', 'LoopStatement']):
                return self.forwarded_range_requests(source, clause, returned, placeholders)
            if placeholders is list[string] and clause.children.get(0).kind == 'ForStatement':
                if source.body.len() == 3 and source.body.get(1).kind == 'CallExpression':
                    return self.forwarded_collection_loop(source, clause, returned)
                if source.body.len() == 2:
                    return self.forwarded_range_requests(source, clause, returned, placeholders)
            if source.body.len() == 2 and source.return_type == 'string':
                return self.template_bound_request(source, clause, routine, subject, returned)
            return self.delegate_request_prefix(routine, source, returned, nested, clause)
        let suffix: Option[Node] = None
        if request.kind == 'ReturnStatement' and request.children.len() == 1:
            request := request.children.get(0)
            if (request.kind == 'BinaryExpression' and request.children.len() == 2 and
                request.children.get(1).kind == 'IntegerLiteral' and self.suspension_value(source.return_type)):
                suffix := request
                request := request.children.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != self.effect_key(clause.children.get(count))):
            return statements
        if source.body.len() == 1 and suffix is None and source.return_type == routine.return_type:
            if count == 3 and source.return_type == 'int32' and self.node_kind(request) == 'int32':
                let polled = self.polled_clause_counter(clause, routine)
                if polled.len() != 0:
                    return polled
            let grouped = self.grouped_clause_loop(clause, request)
            if grouped.len() != 0:
                return grouped
        let body: list[Node] = []
        for index in 0..count:
            let statement = clause.children.get(index)
            if self.terminal_clause_value(statement) or self.closed_clause_try(statement):
                body.append(statement)
                continue
            # Only replace a direct return or local initializer. A bare
            # resume or a nested clause has different control-flow rules.
            if (source.body.len() != 1 or source.body.get(0).kind != 'ReturnStatement' or
                source.return_type != routine.return_type or statement.children.len() == 0 or
                statement.kind not in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration']):
                return statements
            let parts: list[Node] = [...statement.children]
            let action = parts.get(parts.len() - 1)
            if action.kind not in ['ResumeExpression', 'AbortExpression'] or action.children.len() != 1:
                return statements
            let answer = action.children.get(0)
            if not self.terminal_clause_value(answer):
                return statements
            if action.kind == 'AbortExpression':
                if statement.kind != 'ReturnStatement':
                    return statements
            else:
                if self.node_kind(answer) != self.node_kind(request):
                    return statements
                if suffix is Node:
                    answer := Node(suffix.kind, suffix.value, suffix.token, [answer, suffix.children.get(1)])
                else if self.node_kind(request) != source.return_type:
                    return statements
            parts.set(parts.len() - 1, answer)
            body.append(Node(statement.kind, statement.value, statement.token, parts))
        return self.expose_clause_try(body, routine, placeholders)

    # A branch can finish a handler by resuming a callback with a
    # literal arithmetic suffix. Substitute only immediate tail returns,
    # preserving each arm's local declarations and evaluation order.
    fn terminal_branch_resumes(self, node: Node, request: Node, operand: Node) -> Option[Node]:
        if self.terminal_clause_value(node):
            return node
        if node.kind == 'ReturnStatement' and node.children.len() == 1:
            let action = node.children.get(0)
            if action.kind != 'ResumeExpression' or action.children.len() != 1:
                return None
            let value = action.children.get(0)
            if self.node_kind(value) != self.node_kind(request) or not self.terminal_clause_value(value):
                return None
            if operand is not request:
                value := Node(operand.kind, operand.value, operand.token, [value, operand.children.get(1)])
            return Node(node.kind, node.value, node.token, [value])
        if node.kind not in ['ConditionalStatement', 'IfStatement', 'ElseStatement', 'Block']:
            return None
        let children: list[Node] = []
        for child in node.children:
            let replacement = self.terminal_branch_resumes(child, request, operand)
            if replacement is not Node:
                return None
            children.append(replacement)
        return Node(node.kind, node.value, node.token, children)

    fn terminal_clause_value(self, node: Node, caught: bool = false) -> bool:
        if node.kind in ['ResumeExpression', 'AbortExpression', 'HandleExpression', 'TryStatement'] or node.kind == 'TryExpression' and not caught:
            return false
        for child in node.children:
            if not self.terminal_clause_value(child, caught=caught):
                return false
        return true

    fn plain_effect_print(self, node: Node) -> bool:
        for argument in node.children:
            if self.suspension_input_call(argument):
                continue
            if (argument.kind != 'ClassMemberAccess' or argument.children.len() != 1 or
                argument.children.get(0).kind != 'ClassMemberAccess' or argument.children.get(0).children.len() != 0):
                return false
        return true

    fn fold_element(self, collection: string) -> string:
        if collection == 'string':
            return 'char'
        if set_element(collection) != '':
            return set_element(collection)
        let fixed = array_parts(collection)
        return fixed.len() == 2 ? fixed.get(0) : self.fold_sequence_element(collection)

    # List and array folds retain the source for the whole handler and an element
    # for the duration of its own clause. Each answer starts at the same
    # saved cursor, but the following iteration re-reads the shared list.
    fn handle_collection_fold(self, node: Node, clause: Node, routine: Signature, operation: Signature, operation_key: string,
                        statements: list[Node], cleanup: list[Node]) -> Result[Operand, CodegenError]:
        let count = statements.len()
        let initial = statements.get(count - 3)
        let repeat_loop = statements.get(count - 2)
        let returned = statements.get(count - 1)
        let kind = routine.return_type
        for statement in cleanup:
            if (statement.kind != 'CallExpression' or statement.value != 'print' or statement.children.len() != 1 or
                statement.children.get(0).kind != 'StringLiteral'):
                return Err(unsupported(statement))
        if kind == 'string':
            return self.handle_template_fold(node, clause, routine, operation, operation_key, statements, cleanup)
        let constant_result = initial.kind == 'EffectLoopResult'
        let scalar_cursor = constant_result and initial.value == '@scalar'
        let delegated = constant_result and initial.value == '@forward'
        if delegated and (operation.parameter_types.len() > 1 or
            operation.parameter_types.len() == 1 and operation.parameter_types.get(0) != 'int32' or operation.return_type != 'int32'):
            return Err(unsupported(clause))
        if scalar_cursor and (operation.parameter_types.len() != 1 or operation.parameter_types.get(0) != 'char'):
            return Err(unsupported(clause))
        if (not self.suspension_value(kind) or not scalar_cursor and not delegated and not self.fold_input_allowed(operation, repeat_loop, routine) or not self.suspension_type(operation.return_type) or
            initial.children.len() == 0 or routine.measure_group != '' or routine.asynchronous):
            return Err(unsupported(clause))
        if not constant_result and (initial.kind != 'VariableDeclaration' or self.node_kind(initial) != kind or
            returned.kind != 'ReturnStatement' or returned.children.len() != 1 or returned.children.get(0).kind != 'Identifier' or
            returned.children.get(0).value != initial.value):
            return Err(unsupported(clause))
        let seed = initial.children.get(initial.children.len() - 1)
        if seed.kind != 'IntegerLiteral':
            return Err(unsupported(seed))
        let source = repeat_loop.children.get(1)
        let collection = self.fold_source_kind(source, routine)
        let element = self.fold_element(collection)
        let bindings = repeat_loop.children.get(0).children
        if bindings.len() not in [1, 2] or element == '':
            return Err(unsupported(repeat_loop))
        for binding in bindings:
            if binding.kind != 'IdentifierPattern' or binding.value == initial.value:
                return Err(unsupported(binding))
        let body = repeat_loop.children.get(2).children
        let guarded = body.len() == 1 and body.get(0).kind == 'ConditionalStatement'
        if guarded:
            let arms = body.get(0).children
            if (arms.len() != 1 or element != 'bool' or arms.get(0).children.get(0).kind != 'Identifier' or
                arms.get(0).children.get(0).value != bindings.get(bindings.len() - 1).value):
                return Err(unsupported(repeat_loop))
            body := arms.get(0).children.get(1).children
        if body.len() < (delegated ? 1 : 2) or body.get(0).kind != 'VariableDeclaration' or body.get(0).value == initial.value:
            return Err(unsupported(repeat_loop))
        for index in 1..body.len():
            let action = body.get(index)
            if delegated:
                continue
            if scalar_cursor:
                if not self.suspension_quiet_statement(action, {}, true):
                    return Err(unsupported(action))
            else if index + 1 < body.len() and (action.kind != 'CallExpression' or action.value != 'print' or not self.suspension_input_call(action)):
                return Err(unsupported(action))
        let declaration = body.get(0)
        let request = declaration.children.get(declaration.children.len() - 1)
        let step = body.get(body.len() - 1)
        if (request.kind != 'PerformExpression' or request.children.len() != operation.parameter_types.len() + 1 or
            self.effect_key(request.children.get(operation.parameter_types.len())) != operation_key or
            scalar_cursor and (request.children.get(0).kind != 'Identifier' or
                               request.children.get(0).value != bindings.get(bindings.len() - 1).value) or
            not constant_result and (step.kind != 'AssignmentExpression' or step.children.get(0).kind != 'Identifier' or
            step.children.get(0).value != initial.value or not self.suspension_input_call(step.children.get(1)))):
            return Err(unsupported(repeat_loop))

        let subject = node.children.get(0)
        let captured = initial.kind == 'EffectLoopResult' and initial.value == '@capture'
        let forwarded = delegated or captured or initial.kind == 'EffectLoopResult' and initial.value == '@match.item'
        let argument_suffix = ''
        if routine.parameters.len() != subject.children.len() or not forwarded and routine.parameters.len() > 1:
            return Err(unsupported(subject))
        let start = self.managed_slots.len()
        let items = Operand { kind: collection, value: '' }
        if forwarded:
            let position = routine.parameter_index(source.value)
            if position < 0 or routine.parameter_types.get(position) != collection:
                return Err(unsupported(source))
            let arguments = try self.call_arguments(subject, routine, self.scope, symbol(self.scope, routine.name))
            items := arguments.get(position)
            if captured:
                let index = routine.parameter_index(initial.children.get(0).value)
                if index < 0 or routine.parameter_types.get(index) != 'string':
                    return Err(unsupported(initial))
                argument_suffix := `, ptr {arguments.get(index).value}`
        else if routine.parameters.len() == 1:
            if (count != 3 or source.kind != 'Identifier' or routine.parameters.get(0).value != source.value or
                routine.parameter_types.get(0) != collection):
                return Err(unsupported(source))
            let arguments = try self.call_arguments(subject, routine, self.scope, symbol(self.scope, routine.name))
            items := arguments.get(0)
        else:
            let items_node = source
            if count == 4:
                let binding = statements.get(0)
                if binding.kind != 'VariableDeclaration' or source.kind != 'Identifier' or source.value != binding.value:
                    return Err(unsupported(binding))
                items_node := binding.children.get(binding.children.len() - 1)
            if items_node.kind not in ['ListLiteral', 'ArrayLiteral']:
                if (collection != 'string' or items_node.kind not in ['StringLiteral', 'StringTemplate', 'CallExpression'] or
                    not self.suspension_input_call(items_node)):
                    return Err(unsupported(items_node))
            for child in items_node.children:
                if not self.stage_literal(child, {}):
                    return Err(unsupported(child))
            items := self.hold_argument(try self.expression(items_node))
        let value = try self.convert(try self.expression(seed), kind, seed)
        let key_value = encoding.hex(encoding.utf8(`{self.scope}:{routine.name}:{kind}`))
        let family = collection == 'string' ? 'loop.string' : 'fold'
        let label = `.sigil.effect.{family}.{key_value}.{node.token.line}.{node.token.column}.{self.next_label()}`
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let context = try self.clause_environment(clause, self.effect_handlers)
        let stage = EffectResumption { callback: `@{label}.resume`, returned: kind, argument: operation.return_type,
            handlers: '%handlers', signal: '%signal', frame: '%frame', original_used: '%used' }
        let _ = try self.emit_split_clause(label, clause, stage, self.effect_handlers, operation, 'null',
                                            environment=context, define_only=true)
        try self.emit_collection_fold(label, stage, collection, bindings, initial, request, body, cleanup, guarded)
        let ty = self.layouts.llvm_type(kind)
        let offset = collection == 'string' ? `{argument_suffix}, i64 0` : argument_suffix
        let state = `ptr {items.value}, i64 0, {ty} {value.value}, ptr {self.effect_handlers}, ptr {self.effect_signal}, ptr {context}{offset}`
        let result = self.output(`call {ty} @{label}.walk({state})`)
        try self.check_effect_abort()
        self.release_temporaries(start)
        self.effect_signal := previous
        return Ok(Operand { kind: kind, value: result })

    # A direct identity helper does not change its string argument.
    # Preserve its immutable version when a later request suspends the
    # branch, even if the outer handler resumes more than once.
    fn forward_identity_capture(self, routine: Signature, callback: Signature, clause: Node) -> list[Node]:
        let returned = callback.body.get(0)
        let iteration = clause.children.get(0)
        let finish = clause.children.get(1)
        let block = iteration.children.get(2)
        if (returned.kind != 'ReturnStatement' or returned.children.len() != 1 or finish.children.len() != 1 or
            finish.children.get(0).kind != 'IntegerLiteral' or block.children.len() != 1 or
            block.children.get(0).kind != 'ConditionalStatement' or self.node_kind(iteration.children.get(1)) != 'list[bool]'):
            return []
        let first = returned.children.get(0)
        let conditional = block.children.get(0)
        if (first.kind != 'PerformExpression' or first.children.len() != 1 or conditional.children.len() != 1 or
            self.effect_key(first.children.get(0)) != self.effect_key(clause.children.get(2))):
            return []
        let arm = conditional.children.get(0)
        let body = arm.children.get(1).children
        if body.len() != 4 or body.get(0).kind != 'VariableDeclaration' or body.get(1).kind != 'VariableDeclaration':
            return []
        let local_value = body.get(0)
        let binding = body.get(1)
        let action = body.get(3)
        if (local_value.children.len() == 0 or self.node_kind(local_value) != 'string' or
            not self.echo_identifier(body.get(2), local_value.value) or action.kind != 'ResumeExpression' or
            action.children.len() != 1 or action.children.get(0).kind != 'Identifier' or action.children.get(0).value != binding.value):
            return []
        let call = local_value.children.get(local_value.children.len() - 1)
        if call.kind != 'CallExpression' or call.children.len() != 1 or call.children.get(0).kind != 'Identifier':
            return []
        let argument = call.children.get(0)
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.module_name != self.scope or target.asynchronous or target.measure_group != '' or
            target.parameters.len() != 1 or target.parameter_types.get(0) != 'string' or target.return_type != 'string' or
            target.body.len() != 1 or target.body.get(0).kind != 'ReturnStatement' or target.body.get(0).children.len() != 1 or
            target.body.get(0).children.get(0).kind != 'Identifier' or target.body.get(0).children.get(0).value != target.parameters.get(0).value or
            routine.parameter_index(call.value) >= 0 or routine.parameter_index(argument.value) < 0 or
            self.references_loop_index(iteration.children.get(0).children, argument.value) or binding.value == argument.value):
            return []
        let echo = Node('CallExpression', 'print', body.get(2).token, [argument])
        let steps = Node('Block', '', arm.token, [binding, echo])
        let action_arm = Node(arm.kind, arm.value, arm.token, [arm.children.get(0), steps])
        let guarded = Node(conditional.kind, conditional.value, conditional.token, [action_arm])
        let parts: list[Node] = [...iteration.children]
        parts.set(2, Node(block.kind, block.value, block.token, [guarded]))
        let seed = Node('EffectLoopResult', '@capture', finish.token, [argument, finish.children.get(0)])
        return [seed, Node(iteration.kind, iteration.value, iteration.token, parts), finish]
