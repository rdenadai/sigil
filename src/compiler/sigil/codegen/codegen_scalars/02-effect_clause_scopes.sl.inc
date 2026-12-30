    # A direct delegated resume keeps the enclosing clause alive until its
    # callback finishes. Keep the locals outside the try in the snapshot so
    # every resumed or abandoned frame runs finally against its own slots.
    fn delegated_scope(self, statements: list[Node], routine: Signature, subject: Node) -> list[Node]:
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
            if (call.kind != 'CallExpression' or call.children.len() != 0 or clause.children.len() not in [3, 4] or
                clause.children.get(clause.children.len() - 1).children.len() != 0):
                return statements
            let action = clause.children.get(0)
            let wrapped = action.kind == 'TryStatement' and action.children.len() == 2 and action.children.get(1).kind == 'FinallyClause'
            let binding: Option[Node] = None
            let completed: Option[Node] = None
            if clause.children.len() == 4:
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
                if argument.kind != 'Identifier' or self.local_or_global(argument.value) is StorageSlot:
                    return statements
                name := argument.value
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
                for index in (outer.len() + 1)..statements.len():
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
                if not self.effect_append_cleanup(final_clause.children, saved):
                    return None
                for command in final_clause.children:
                    cleanup.append(command)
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
                             'PerformExpression', 'OperationReference', 'OperationName']:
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
