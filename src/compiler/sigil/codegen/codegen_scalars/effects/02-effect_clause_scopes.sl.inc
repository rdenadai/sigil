    # A direct delegated resume keeps the enclosing clause alive until its
    # callback finishes. Keep the locals outside the try in the snapshot so
    # every resumed or abandoned frame runs finally against its own slots.
    fn delegated_scope(self, statements: list[Node], routine: Signature, subject: Node, placeholders: list[string]) -> list[Node]:
        if (routine.parameters.len() != subject.children.len() or routine.asynchronous or
            routine.measure_group != '' or routine.generics.names.len() != 0):
            return statements
        let outer: list[Node] = []
        let used: set[string] = {}
        for parameter in routine.parameters:
            used.add(parameter.value)
        for statement in statements:
            if (statement.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or
                statement.children.len() == 0):
                return statements
            let expression = statement.children.get(statement.children.len() - 1)
            if expression.kind != 'HandleExpression':
                if statement.kind == 'ReturnStatement' or not self.suspension_prefix_expression(expression):
                    return statements
                outer.append(statement)
                used.add(statement.value)
                continue
            if expression.children.len() != 2 or self.node_kind(expression) != routine.return_type:
                return statements
            let clause = expression.children.get(1)
            let call = expression.children.get(0)
            if call.kind == 'CallExpression' and call.children.len() == 1 and clause.children.len() == 3:
                return self.nested_delegated_scope(statements, routine, subject, outer, statement, call, clause, placeholders)
            if (call.kind != 'CallExpression' or call.children.len() != 0 or clause.children.len() not in [3, 4] or
                clause.children.get(clause.children.len() - 1).children.len() != 0):
                return statements
            let position_in_body = outer.len()
            let entry = self.scoped_resume_entry(clause, outer, placeholders)
            if entry is not Node:
                return statements
            let action = entry
            let wrapped = action.kind == 'TryStatement' and action.children.len() == 2 and action.children.get(1).kind == 'FinallyClause'
            let binding: Option[Node] = None
            let completed: Option[Node] = None
            if clause.children.len() == 4 and not wrapped:
                # A try entered after resume runs its cleanup only when the
                # callback finishes. Discarding the suspension must skip it.
                let follow = clause.children.get(1)
                if (action.kind != 'VariableDeclaration' or follow.kind != 'TryStatement' or
                    follow.children.len() != 2 or follow.children.get(1).kind != 'FinallyClause' or
                    follow.children.get(0).children.len() != 1 or statement.kind == 'ReturnStatement' or
                    self.references_loop_index(follow.children.get(1).children, action.value)):
                    return statements
                binding := self.delegated_answer([action, follow.children.get(0).children.get(0)])
                completed := follow.children.get(1)
            else if wrapped:
                binding := self.delegated_answer(action.children.get(0).children)
            else if action.kind == 'ResumeExpression' and action.children.len() == 1:
                binding := action.children.get(0)
            else if action.kind == 'ReturnStatement':
                binding := self.delegated_answer([action])
            if binding is not Node or not self.suspension_input_call(binding):
                return statements
            let position = routine.parameter_index(call.value)
            let name = call.value
            if position >= 0:
                let argument = subject.children.get(position)
                if argument.kind != 'Identifier':
                    return statements
                name := argument.value
                let storage = self.local_or_global(name)
                if storage is StorageSlot:
                    let invoke = Node(call.kind, name, argument.token, [])
                    let fixed = self.fixed_handler_callback(invoke, storage)
                    if fixed is not Signature:
                        return statements
                    name := fixed.name
            let callback = self.signatures.get(qualified(self.scope, name))
            if (callback is not Signature or callback.body.len() < 2 or callback.generics.names.len() != 0 or
                callback.parameters.len() != 0 or callback.return_type != routine.return_type or
                callback.measure_group != '' or callback.asynchronous):
                return statements
            let initial = callback.body.get(0)
            let last = callback.body.get(callback.body.len() - 1)
            if (initial.kind != 'VariableDeclaration' or used.contains(initial.value) or
                last.kind != 'ReturnStatement' or last.children.len() != 1):
                return statements
            let first = initial.children.get(initial.children.len() - 1)
            let operation = self.effect_key(clause.children.get(clause.children.len() - 2))
            if (first.kind != 'PerformExpression' or first.children.len() != 1 or
                self.effect_key(first.children.get(0)) != operation or
                self.count_effect_requests(callback.body, operation) != 1 or
                self.node_kind(first) != self.node_kind(binding)):
                return statements
            let inputs: list[Node] = [...initial.children]
            inputs.set(inputs.len() - 1, binding)
            let body = [Node(initial.kind, initial.value, initial.token, inputs)]
            used.add(initial.value)
            for index in 1..(callback.body.len() - 1):
                let binding_node = callback.body.get(index)
                if (binding_node.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or used.contains(binding_node.value)):
                    return statements
                used.add(binding_node.value)
                body.append(binding_node)
            let extra: list[Node] = []
            if statement.kind == 'ReturnStatement':
                body.append(last)
            else:
                if used.contains(statement.value) or not self.suspension_input_call(last.children.get(0)):
                    return statements
                let fields: list[Node] = [...statement.children]
                fields.set(fields.len() - 1, last.children.get(0))
                body.append(Node(statement.kind, statement.value, statement.token, fields))
                for index in (position_in_body + 1)..statements.len():
                    extra.append(statements.get(index))
                if extra.len() == 0:
                    return statements
            if completed is Node:
                body.append(Node('EffectCleanup', '', completed.token, completed.children))
            if not wrapped:
                return [...outer, ...body, ...extra]
            let cleanup = action.children.get(1)
            let block = Node('Block', '', action.children.get(0).token, body)
            if extra.len() == 0:
                outer.append(Node(action.kind, action.value, action.token, [block, cleanup]))
            else:
                let tail = Node('Block', '', action.token, extra)
                outer.append(Node('EffectBoundTry', '', action.token, [block, cleanup, tail]))
            return outer
        return statements

    fn delegated_answer(self, body: list[Node]) -> Option[Node]:
        if body.len() not in [1, 2]:
            return None
        let returned = body.get(body.len() - 1)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let result = returned.children.get(0)
        if body.len() == 2:
            let binding = body.get(0)
            if (binding.kind != 'VariableDeclaration' or result.kind != 'Identifier' or result.value != binding.value):
                return None
            result := binding.children.get(binding.children.len() - 1)
        return result.kind == 'ResumeExpression' and result.children.len() == 1 ? result.children.get(0) : None

    # When the first operation belongs to the outer scope, the continuation
    # is the remainder of the callback under its original, inner handler.
    # Keep the first answer as a parameter of that branch so that each outer
    # resume gets independent inner locals and the same enclosing captures.
    fn delegate_request_prefix(self, routine: Signature, callback: Signature, returned: Node,
                               nested: Node, clause: Node) -> list[Node]:
        let first = callback.body.get(0)
        if (callback.body.len() < 3 or first.value == '_' or routine.parameter_index(first.value) >= 0 or
            callback.body.get(1).kind != 'VariableDeclaration'):
            return [returned]
        let second = callback.body.get(1)
        let initial = first.children.get(first.children.len() - 1)
        let next = second.children.get(second.children.len() - 1)
        let operation = self.effect_key(clause.children.get(clause.children.len() - 2))
        if (initial.kind != 'PerformExpression' or initial.children.len() != 1 or
            self.effect_key(initial.children.get(0)) == operation or
            next.kind != 'PerformExpression' or next.children.len() != 1 or
            self.effect_key(next.children.get(0)) != operation or
            self.count_effect_requests(callback.body, operation) != 1 or
            self.count_effect_requests(callback.body, self.effect_key(initial.children.get(0))) != 1):
            return [returned]
        # Retain only the saved binding, not its already executed initializer.
        let remaining: list[Node] = [...callback.body]
        remaining.set(0, Node(first.kind, first.value, first.token, []))
        let branch = Node('EffectBranch', '@delegated', nested.token, remaining)
        let handled = Node(nested.kind, nested.value, nested.token, [branch, clause])
        return [first, Node(returned.kind, returned.value, returned.token, [handled])]

    fn handle_delegated_branch(self, node: Node, clause: Node, kind: string) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let first = subject.children.get(0)
        let second = subject.children.get(1)
        let request = second.children.get(second.children.len() - 1)
        let operation = try self.effect_operation(request.children.get(0))
        let body: list[Node] = []
        for index in 1..subject.children.len():
            body.append(subject.children.get(index))
        let kinds = [self.node_kind(first)]
        let signature = Signature(subject.value, subject.token, [first], kinds, kind, body, GenericParameters())
        let suspension = EffectSuspension(signature, operation, request, [], [], [], 0, body, kinds, None)
        return self.emit_suspension(node, clause, kind, suspension)

    # No prefix of a protected region may be replayed. Descend only through
    # guaranteed entries and the first evaluated operand. Keep the entire
    # try in the continuation so ordinary catch, break and continue lowering
    # applies. A discarded frame has only the pending finally blocks.
    fn protected_entry_request(self, statement: Node, saved: set[string], cleanup: list[Node]) -> Option[Node]:
        if statement.kind == 'ForStatement' and statement.children.len() == 3:
            let domain = statement.children.get(1)
            let body = statement.children.get(2).children
            if (domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
                domain.children.get(0).kind != 'IntegerLiteral' or domain.children.get(1).kind != 'IntegerLiteral' or
                domain.children.get(0).value != '0' or domain.children.get(1).value != '1' or body.len() == 0 or
                body.get(0).kind != 'TryStatement'):
                return None
            for binding in statement.children.get(0).children:
                if binding.kind != 'IdentifierPattern' or self.references_loop_index(body, binding.value):
                    return None
            return self.protected_entry_request(body.get(0), saved, cleanup)
        if statement.kind == 'TryStatement':
            let body = statement.children.get(0).children
            if body.len() == 0:
                return None
            let request = self.protected_entry_request(body.get(0), saved, cleanup)
            let final_clause = statement.children.get(statement.children.len() - 1)
            if final_clause.kind == 'FinallyClause':
                for command in final_clause.children:
                    if command.kind in ['VariableDeclaration', 'ConstantDeclaration'] and command.children.len() > 0:
                        if not self.tail_capture_quiet(command.children.get(command.children.len() - 1)):
                            return None
                    else if (command.kind == 'AssignmentExpression' and command.token.value == ':=' and
                             command.children.get(0).kind == 'Identifier' and saved.contains(command.children.get(0).value) and
                             self.suspension_input_call(command.children.get(1))):
                        continue
                    else if not self.effect_append_cleanup([command], saved):
                        return None
                cleanup.append(Node('EffectCleanup', '', final_clause.token, final_clause.children))
            return request
        let expression = statement
        if statement.kind == 'AssignmentExpression':
            if statement.token.value != ':=' or statement.children.get(0).kind != 'Identifier':
                return None
            expression := statement.children.get(1)
        else if statement.kind in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration'] and statement.children.len() > 0:
            expression := statement.children.get(statement.children.len() - 1)
        let request = self.first_effect_suspension(expression, saved)
        if request is not Node:
            return None
        for index in 0..(request.children.len() - 1):
            if not self.stage_literal(request.children.get(index), saved):
                return None
        return request

    # Turn a callback formatting its only answer into a normal local
    # initializer. The input and all prefix bindings stay before the
    # forwarded request; interpolation and the suffix belong to each copy.
    fn template_bound_request(self, callback: Signature, clause: Node, routine: Signature,
                              subject: Node, original: Node) -> list[Node]:
        let first = callback.body.get(0)
        let last = callback.body.get(1)
        let count = clause.children.len() - 2
        if first.children.len() == 0:
            return [original]
        let request = first.children.get(first.children.len() - 1)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != self.effect_key(clause.children.get(count)) or
            last.kind != 'ReturnStatement' or last.children.len() != 1 or last.children.get(0).kind != 'StringTemplate'):
            return [original]
        let template = last.children.get(0)
        let steps: list[Node] = []
        for index in 0..count:
            steps.append(clause.children.get(index))
        if steps.len() == 2 and steps.get(0).kind == 'ConditionalStatement' and steps.get(0).children.len() == 1:
            let branch = steps.get(0).children.get(0)
            let test = branch.children.get(0)
            if test.kind == 'Identifier':
                let index = routine.parameter_index(test.value)
                if index < 0 or routine.parameters.len() != subject.children.len():
                    return [original]
                test := subject.children.get(index)
            if test.kind != 'BooleanLiteral':
                return [original]
            if test.value == 'false':
                let alternate = steps.get(1)
                if alternate.kind == 'ReturnStatement' and self.terminal_clause_value(alternate):
                    return [alternate]
                return [original]
            steps := branch.children.get(1).children
        if steps.len() == 0 or steps.get(steps.len() - 1).kind != 'ReturnStatement':
            return [original]
        let commands: list[Node] = []
        let resumed = false
        for step in steps:
            if self.terminal_clause_value(step):
                commands.append(step)
                continue
            if resumed or step.kind != 'VariableDeclaration' or step.children.len() == 0:
                return [original]
            let parts: list[Node] = [...step.children]
            let action = parts.get(parts.len() - 1)
            if action.kind != 'ResumeExpression' or action.children.len() != 1:
                return [original]
            let answer = action.children.get(0)
            if answer.kind != 'PerformExpression' or self.node_kind(answer) != self.node_kind(request):
                return [original]
            let formatted: list[Node] = []
            let inserted = false
            for part in template.children:
                if part.kind == 'TemplateText':
                    formatted.append(part)
                else if not inserted and part.kind == 'Identifier' and part.value == first.value:
                    inserted := true
                    formatted.append(answer)
                else:
                    return [original]
            if not inserted:
                return [original]
            parts.set(parts.len() - 1, Node(template.kind, template.value, template.token, formatted))
            commands.append(Node(step.kind, step.value, step.token, parts))
            resumed := true
        return resumed ? commands : [original]

    # A captured clause outlives each invocation of the inner callback.
    # Preserve both lexical environments when a branch shadows a parameter
    # or an earlier binding, and keep the original callback's finalizer
    # separate from that of each resumed copy.
    fn scoped_terminal_request(self, routine: Signature, initial: Node, clause: Node,
                               placeholders: list[string]) -> list[Node]:
        let returned = initial
        let cleanup: Option[Node] = None
        if initial.kind == 'TryStatement' and initial.children.len() == 2 and initial.children.get(0).children.len() == 1:
            let last = initial.children.get(1)
            if last.kind != 'FinallyClause' or not self.effect_append_cleanup(last.children, {}):
                return []
            returned := initial.children.get(0).children.get(0)
            cleanup := last
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return []
        let result = returned.children.get(0)
        let performed = result
        if result.kind == 'BinaryExpression' and result.children.get(1).kind == 'IntegerLiteral' and self.suspension_value(routine.return_type):
            performed := result.children.get(0)
        let count = clause.children.len() - 2
        if (performed.kind != 'PerformExpression' or performed.children.len() != 1 or
            self.effect_key(performed.children.get(0)) != self.effect_key(clause.children.get(count))):
            return []
        let steps: list[Node] = []
        let nested = false
        for index in 0..count:
            let step = clause.children.get(index)
            nested := nested or step.kind == 'ConditionalStatement'
            steps.append(step)
        if not nested:
            return []
        let commands: list[Node] = []
        let names: map[string, string] = {}
        for parameter in routine.parameters:
            names.set(parameter.value, parameter.value)
        if not self.flatten_clause_scope(steps, names, commands, placeholders):
            return []
        let body: list[Node] = []
        let resumed = false
        for command in commands:
            if self.terminal_clause_value(command):
                body.append(command)
                continue
            if resumed or command.kind != 'VariableDeclaration' or command.children.len() == 0:
                return []
            let parts: list[Node] = [...command.children]
            let action = parts.get(parts.len() - 1)
            if action.kind != 'ResumeExpression' or action.children.len() != 1:
                return []
            let answer = action.children.get(0)
            if answer.kind != 'PerformExpression' or self.node_kind(answer) != self.node_kind(performed):
                return []
            if result is not performed:
                answer := Node(result.kind, result.value, result.token, [answer, result.children.get(1)])
            parts.set(parts.len() - 1, answer)
            body.append(Node(command.kind, command.value, command.token, parts))
            if cleanup is Node:
                body.append(Node('EffectCleanup', '', cleanup.token, cleanup.children))
            resumed := true
        if not resumed:
            return []
        if cleanup is Node:
            let block = Node('Block', '', initial.token, body)
            return [Node(initial.kind, initial.value, initial.token, [block, cleanup])]
        return body

    fn flatten_clause_scope(self, steps: list[Node], parent_names: map[string, string],
                            commands: list[Node], placeholders: list[string]) -> bool:
        let names: map[string, string] = {}
        for name, value in parent_names:
            names.set(name, value)
        for step in steps:
            if step.kind == 'ConditionalStatement' and step.children.len() == 1:
                let branch = step.children.get(0)
                let test = branch.children.get(0)
                if test.kind != 'BooleanLiteral' or test.value != 'true':
                    return false
                if not self.flatten_clause_scope(branch.children.get(1).children, names, commands, placeholders):
                    return false
                continue
            if step.kind not in ['VariableDeclaration', 'CallExpression', 'ReturnStatement']:
                return false
            let command = self.scoped_clause_node(step, names, placeholders)
            if command is not Node:
                return false
            if step.kind == 'VariableDeclaration':
                names.set(step.value, command.value)
            commands.append(command)
        return true

    fn scoped_clause_node(self, node: Node, names: map[string, string], placeholders: list[string]) -> Option[Node]:
        if node.kind not in ['VariableDeclaration', 'CallExpression', 'ReturnStatement', 'Identifier', 'TypeAnnotation',
                             'StringTemplate', 'TemplateText', 'StringLiteral', 'IntegerLiteral', 'ResumeExpression',
                             'PerformExpression', 'OperationReference', 'OperationName', 'TryStatement', 'Block',
                             'FinallyClause', 'AssignmentExpression', 'BinaryExpression']:
            return None
        let parts: list[Node] = []
        for child in node.children:
            let renamed = self.scoped_clause_node(child, names, placeholders)
            if renamed is not Node:
                return None
            parts.append(renamed)
        let name = node.value
        if node.kind == 'VariableDeclaration':
            name := `@clause.{node.value}.{placeholders.len()}`
        else if node.kind == 'Identifier':
            let current = names.get(node.value)
            if current is string:
                name := current
        if name != node.value:
            let original = self.kinds.get(key(node.kind, node.token, node.value))
            let id = key(node.kind, node.token, name)
            if original is not Annotation or self.kinds.get(id) is not None:
                return None
            self.kinds.set(id, Annotation { ...original, value: name })
            placeholders.append(id)
        return Node(node.kind, name, node.token, parts)

    # When the delegated operation resumes exactly once at the end of
    # its clause, the callback suffix runs in the same outer copy. Keep
    # mutable parameter slots in that frame, including shared heap aliases.
    fn resume_delegated_request(self, routine: Signature, callback: Signature, clause: Node) -> list[Node]:
        let commands = callback.body
        let wrapper: Option[Node] = None
        if commands.len() == 1 and commands.get(0).kind == 'TryStatement':
            let protected = commands.get(0)
            if protected.children.len() != 2 or protected.children.get(1).kind != 'FinallyClause':
                return []
            if not self.effect_append_cleanup(protected.children.get(1).children, {}):
                return []
            wrapper := protected
            commands := protected.children.get(0).children
        if commands.len() != 3 or commands.get(2).kind != 'ReturnStatement':
            return []
        let first = commands.get(0)
        let second = commands.get(1)
        for item in [first, second]:
            if (item.kind != 'VariableDeclaration' or item.children.len() == 0 or item.value == '_' or
                routine.parameter_index(item.value) >= 0):
                return []
            let request = item.children.get(item.children.len() - 1)
            if request.kind != 'PerformExpression' or request.children.len() != 1:
                return []
        let count = clause.children.len() - 2
        for index in 0..count:
            let action = clause.children.get(index)
            if self.references_loop_index([action], first.value) or self.references_loop_index([action], second.value):
                return []
        let operation = self.effect_key(clause.children.get(count))
        let outer = first.children.get(first.children.len() - 1)
        let inner = second.children.get(second.children.len() - 1)
        if (self.effect_key(outer.children.get(0)) == operation or self.effect_key(inner.children.get(0)) != operation or
            self.count_effect_requests(commands, operation) != 1):
            return []
        let steps = [first]
        for index in 0..(count - 1):
            let step = clause.children.get(index)
            if (step.kind not in ['AssignmentExpression', 'ClassMemberAccess', 'CallExpression'] or
                not self.terminal_clause_value(step)):
                return []
            steps.append(step)
        let action = clause.children.get(count - 1)
        if action.kind == 'ReturnStatement' and action.children.len() == 1:
            action := action.children.get(0)
        if action.kind != 'ResumeExpression' or action.children.len() != 1:
            return []
        let answer = action.children.get(0)
        if self.node_kind(answer) != self.node_kind(inner) or not self.suspension_input_call(answer):
            return []
        let arguments: list[Node] = [...second.children]
        arguments.set(arguments.len() - 1, answer)
        steps.append(Node(second.kind, second.value, second.token, arguments))
        steps.append(commands.get(2))
        if wrapper is Node:
            let block = Node('Block', '', wrapper.token, steps)
            return [Node(wrapper.kind, wrapper.value, wrapper.token, [block, wrapper.children.get(1)])]
        return steps


    # A try entered after the request belongs only to completed copies.
    # Nested entry scopes stay intact for normal returns and catches. The
    # protected-entry path collects their discard cleanups inside out.
    fn suspension_enclosed_by(self, statements: list[Node], last: Node, operation: string) -> bool:
        if last.kind != 'TryStatement' or last.children.len() != 2 or last.children.get(1).kind != 'FinallyClause':
            return false
        let body = last.children.get(0).children
        if body.len() > 0 and body.get(0).kind == 'TryStatement' and self.count_effect_requests(statements, operation) == 1:
            return false
        for index in 0..(statements.len() - 1):
            if self.count_effect_requests([statements.get(index)], operation) > 0:
                return false
        return true

    # Clause-local declarations must not shadow the caller's slots after
    # a forwarded callback completes. Each binding receives a frame name.
    fn scoped_resume_entry(self, clause: Node, prefix: list[Node], placeholders: list[string]) -> Option[Node]:
        let action = clause.children.get(0)
        if clause.children.len() == 4:
            if action.kind != 'VariableDeclaration' or action.children.len() == 0:
                return None
            let initial = action.children.get(action.children.len() - 1)
            if initial.kind == 'ResumeExpression':
                return action
            if not self.tail_capture_quiet(initial):
                return None
            let slot = self.scoped_clause_node(action, {}, placeholders)
            if slot is not Node:
                return None
            let renamed = self.scoped_clause_node(clause.children.get(1), {action.value: slot.value}, placeholders)
            if renamed is not Node or renamed.kind != 'TryStatement':
                return None
            prefix.append(slot)
            action := renamed
        if action.kind != 'TryStatement':
            return action
        let finalizers: list[Node] = []
        let body = action
        loop body.kind == 'TryStatement':
            if body.children.len() != 2 or body.children.get(1).kind != 'FinallyClause':
                return None
            let cleanup = body.children.get(1)
            finalizers := [Node('EffectCleanup', '', cleanup.token, cleanup.children), ...finalizers]
            let protected = body.children.get(0)
            if protected.children.len() != 1 or protected.children.get(0).kind != 'TryStatement':
                if finalizers.len() == 1:
                    return action
                let tail = Node(cleanup.kind, cleanup.value, cleanup.token, finalizers)
                return Node(action.kind, action.value, action.token, [protected, tail])
            body := protected.children.get(0)
        return None

    fn save_operation_arguments(self, request: Node, operation: Signature, shape: string, payload: string) -> Result[None, CodegenError]:
        for index in 0..operation.parameter_types.len():
            let node = request.children.get(index)
            let kind = operation.parameter_types.get(index)
            if node.kind == 'EffectResultPayload':
                try self.save_success_payload(node, shape, payload, kind)
                continue
            let value = try self.convert(try self.expression(node), kind, node)
            let address = self.output(`getelementptr inbounds {shape}, ptr {payload}, i32 0, i32 {index}`)
            self.lines.append(`    store {self.layouts.payload_type(kind)} {self.retain(value)}, ptr {address}`)
        return Ok(None)


    # A failed earlier argument reaches its catch before dispatch. Save
    # the complete result once so the catch and successful continuations
    # each read the original value, without repeating the call.
    fn expose_result_gate(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let prefix: list[Node] = []
        for index in 0..commands.len():
            let statement = commands.get(index)
            if statement.kind != 'TryStatement':
                prefix.append(statement)
                continue
            if self.count_effect_requests(commands, operation) != 1:
                return commands
            let path: list[Node] = []
            let inner = statement
            loop inner.kind == 'TryStatement':
                let block = inner.children.get(0)
                if block.children.len() == 0 or inner.children.get(inner.children.len() - 1).kind == 'FinallyClause':
                    return commands
                path.append(inner)
                inner := block.children.get(0)
            let direct = inner.kind == 'PerformExpression'
            let call = inner
            if not direct:
                if (inner.kind != 'AssignmentExpression' or inner.children.get(0).kind != 'Identifier' or
                    inner.token.value != ':='):
                    return commands
                call := inner.children.get(1)
                if call.kind != 'CallExpression' or call.children.len() != 2:
                    return commands
                let callee = self.signatures.get(qualified(self.scope, call.value))
                if callee is not Signature or user_effects(callee) or callee.asynchronous:
                    return commands
            if call.children.len() != 2 or call.children.get(0).kind != 'TryExpression':
                return commands
            let attempt = call.children.get(0)
            let value = attempt.children.get(0)
            let kind = self.node_kind(value)
            let members = sum_parts(kind)
            let request = direct ? inner : call.children.get(1)
            if (request.kind != 'PerformExpression' or not self.suspension_prefix_expression(value) or
                members.len() != 2 or self.effect_key(request.children.get(request.children.len() - 1)) != operation):
                return commands
            if not direct:
                for argument in 0..(request.children.len() - 1):
                    if not self.stage_literal(request.children.get(argument), {}):
                        return commands
            let stored = self.stage_binding(value, kind, prefix, placeholders)
            let checked = Node(attempt.kind, attempt.value, attempt.token, [stored])
            let arguments = request.children
            let replacement: list[Node] = []
            if direct:
                let argument = Node('EffectResultPayload', '', attempt.token, [stored])
                arguments := [argument, request.children.get(1)]
                replacement := [checked, request]
            else:
                let resumed = Node(call.kind, call.value, call.token, [checked, request])
                replacement := [Node(inner.kind, inner.value, inner.token, [inner.children.get(0), resumed])]
            for depth in 0..path.len():
                let scope = path.get(path.len() - depth - 1)
                let block = scope.children.get(0)
                for tail in 1..block.children.len():
                    replacement.append(block.children.get(tail))
                let parts: list[Node] = [...scope.children]
                parts.set(0, Node(block.kind, block.value, block.token, replacement))
                replacement := [Node(scope.kind, scope.value, scope.token, parts)]
            let dispatched = Node('EffectGuardedOperation', request.value, request.token, arguments)
            prefix.append(Node('EffectTryGate', '', statement.token, [dispatched, replacement.get(0)]))
            for tail in (index + 1)..commands.len():
                prefix.append(commands.get(tail))
            return prefix
        return commands

    fn save_success_payload(self, node: Node, shape: string, payload: string, kind: string) -> Result[None, CodegenError]:
        let value = try self.expression(node.children.get(0))
        let parts = sum_parts(value.kind)
        if parts.len() != 2 or parts.get(0) != kind:
            return Err(unsupported(node))
        let ty = self.layouts.llvm_type(value.kind)
        let tag = self.output(`extractvalue {ty} {value.value}, 0`)
        let success = self.output(`icmp ne i8 {tag}, 0`)
        let id = self.next_label()
        self.lines.append(`    br i1 {success}, label %payload_ok{id}, label %payload_done{id}`)
        self.lines.append(`payload_ok{id}:`)
        let argument = Operand { kind: kind, value: self.output(`extractvalue {ty} {value.value}, 1`) }
        let address = self.output(`getelementptr inbounds {shape}, ptr {payload}, i32 0, i32 0`)
        self.lines.append(`    store {self.layouts.payload_type(kind)} {self.retain(argument)}, ptr {address}`)
        self.lines.append(`    br label %payload_done{id}`)
        self.lines.append(`payload_done{id}:`)
        self.release(value)
        return Ok(None)

    fn suspension_gate_open(self, request: Node, address: string) -> string:
        if request.kind == 'EffectGuardedOperation':
            let tag = self.output(`load i8, ptr {address}`)
            return self.output(`icmp ne i8 {tag}, 0`)
        return self.output(`load i1, ptr {address}`)

    # A declaration outside the loop outlives the temporary with the
    # same name inside its branch. For an immutable scalar literal we can
    # restore the outer binding by using its initializer in later prints.
    fn forward_print_scope(self, callback: Signature, clause: Node, returned: Node) -> list[Node]:
        let original = [returned]
        let count = clause.children.len() - 2
        let outside = clause.children.get(0)
        let iteration = clause.children.get(1)
        let finish = clause.children.get(count - 1)
        if (outside.children.len() == 0 or self.node_kind(outside) != 'int32' or
            iteration.kind not in ['ForStatement', 'LoopStatement'] or finish.kind != 'ReturnStatement' or
            finish.children.len() != 1 or finish.children.get(0).kind != 'IntegerLiteral'):
            return original
        let initial = outside.children.get(outside.children.len() - 1)
        if initial.kind != 'IntegerLiteral':
            return original
        if iteration.kind == 'LoopStatement':
            if count != 3 or iteration.children.len() != 2:
                return original
            let range_loop = self.counter_range(outside, iteration)
            if range_loop is not Node:
                return original
            return self.forward_print_index(callback, clause, range_loop, returned)
        let block = iteration.children.get(2)
        if block.children.len() != 5 - count or block.children.get(0).kind != 'ConditionalStatement':
            return original
        let print_call = (count == 3 ? block.children.get(1) : clause.children.get(2))
        if (print_call.kind != 'CallExpression' or print_call.value != 'print' or print_call.children.len() != 1 or
            print_call.children.get(0).kind != 'Identifier' or print_call.children.get(0).value != outside.value or
            self.references_loop_index(iteration.children.get(0).children, outside.value)):
            return original
        let parts: list[Node] = [...iteration.children]
        parts.set(2, Node(block.kind, block.value, block.token, [block.children.get(0)]))
        let selected = Node(iteration.kind, iteration.value, iteration.token, parts)
        let shorter = Node(clause.kind, clause.value, clause.token, [
            selected, finish, clause.children.get(count), clause.children.get(count + 1)])
        let folded = self.forwarded_collection_loop(callback, shorter, returned)
        if folded.len() != 3 or folded.get(0).value != '@result':
            return original
        let after = Node(print_call.kind, print_call.value, print_call.token, [initial])
        let trailer = Node('Block', '', after.token, [after])
        let seed = Node('EffectLoopResult', count == 4 ? '@finish' : '@after', finish.token, [trailer, finish.children.get(0)])
        folded.set(0, seed)
        return folded

    # A single equality guard on a private counter can select at most
    # one call. No loop state is observable once its iteration is known.
    fn forward_print_index(self, callback: Signature, clause: Node, iteration: Node, returned: Node) -> list[Node]:
        let original = [returned]
        let binding = callback.body.get(0)
        let echo = callback.body.get(1)
        let completed = callback.body.get(2)
        let name = clause.children.get(0).value
        let body = iteration.children.get(2).children
        if (body.len() != 1 or body.get(0).kind != 'ConditionalStatement' or body.get(0).children.len() != 1 or
            binding.children.len() == 0 or not self.echo_identifier(echo, binding.value) or
            completed.kind != 'ReturnStatement' or completed.children.len() != 1 or
            completed.children.get(0).kind != 'Identifier' or completed.children.get(0).value != binding.value):
            return original
        let first = binding.children.get(binding.children.len() - 1)
        let branch = body.get(0).children.get(0)
        let condition = branch.children.get(0)
        let commands = branch.children.get(1).children
        if (first.kind != 'PerformExpression' or first.children.len() != 1 or
            self.effect_key(first.children.get(0)) != self.effect_key(clause.children.get(3)) or
            not self.literal_index_test(condition, name) or commands.len() != 2):
            return original
        let index = condition.children.get(1)
        let limit = iteration.children.get(1).children.get(1)
        if (index.value != '0' and not self.positive_loop_count(index.value) or int64(index.value) >= int64(limit.value)):
            return original
        let item = commands.get(0)
        let resume_node = commands.get(1)
        if (item.kind != 'VariableDeclaration' or item.children.len() == 0 or self.node_kind(item) != self.node_kind(binding) or
            resume_node.kind != 'ResumeExpression' or resume_node.children.len() != 1 or
            resume_node.children.get(0).kind != 'Identifier' or resume_node.children.get(0).value != item.value):
            return original
        let request = item.children.get(item.children.len() - 1)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) == self.effect_key(first.children.get(0))):
            return original
        return [item, Node(echo.kind, echo.value, echo.token, resume_node.children), clause.children.get(2)]

    fn echo_identifier(self, command: Node, name: string) -> bool:
        return (command.kind == 'CallExpression' and command.value == 'print' and command.children.len() == 1 and
                command.children.get(0).kind == 'Identifier' and command.children.get(0).value == name and
                self.signatures.get(qualified(self.scope, 'print')) is None)

    # A constant-result loop can carry an enclosing string through
    # multiple resumptions. The caller owns the argument for the duration
    # of the walk; every continuation binds its own retained copy.
    fn forward_print_capture(self, routine: Signature, call: Node, clause: Node, returned: Node) -> list[Node]:
        if routine.parameter_index(call.value) >= 0 or self.local_or_global(call.value) is StorageSlot:
            return []
        let callback = self.signatures.get(qualified(self.scope, call.value))
        if (callback is Signature and call.children.len() == 0 and callback.parameters.len() == 0 and callback.body.len() == 1 and
            callback.module_name == self.scope and not callback.asynchronous and callback.return_type == routine.return_type and
            callback.generics.names.len() == 0 and callback.measure_group == ''):
            return self.forward_identity_capture(routine, callback, clause)
        if (callback is not Signature or callback.module_name != self.scope or callback.asynchronous or
            callback.return_type != routine.return_type or callback.generics.names.len() != 0 or callback.measure_group != '' or
            callback.parameters.len() != 1 or callback.parameter_types.get(0) != 'string' or call.children.len() != 1 or
            call.children.get(0).kind != 'Identifier' or callback.body.len() != 4):
            return []
        let argument = call.children.get(0)
        let position = routine.parameter_index(argument.value)
        let prefix = callback.body.get(1)
        let binding = callback.body.get(0)
        if (position < 0 or routine.parameter_types.get(position) != 'string' or
            not self.echo_identifier(prefix, callback.parameters.get(0).value) or binding.value == callback.parameters.get(0).value or
            self.references_loop_index([clause.children.get(0)], argument.value)):
            return []
        let body = [binding, callback.body.get(2), callback.body.get(3)]
        let counted = Signature(callback.name, callback.token, [], [], callback.return_type, body, GenericParameters())
        let folded = self.forwarded_collection_loop(counted, clause, returned)
        if folded.len() != 3 or folded.get(0).value != '@result':
            return []
        let iteration = folded.get(1)
        let block = iteration.children.get(2)
        if block.children.len() != 1 or block.children.get(0).kind != 'ConditionalStatement':
            return []
        let conditional = block.children.get(0)
        let arm = conditional.children.get(0)
        let branch = arm.children.get(1)
        if branch.children.len() != 2:
            return []
        let echo = Node(prefix.kind, prefix.value, prefix.token, [argument])
        let steps = Node(branch.kind, branch.value, branch.token, [branch.children.get(0), echo, branch.children.get(1)])
        let action = Node(arm.kind, arm.value, arm.token, [arm.children.get(0), steps])
        let guarded = Node(conditional.kind, conditional.value, conditional.token, [action])
        let updated = Node(block.kind, block.value, block.token, [guarded])
        let parts: list[Node] = [...iteration.children]
        parts.set(2, updated)
        let seed = folded.get(0)
        return [Node(seed.kind, '@capture', seed.token, [argument, seed.children.get(0)]),
                Node(iteration.kind, iteration.value, iteration.token, parts), folded.get(2)]
