    # A callback that returns its sole request directly has an identity
    # continuation. Normalize its handler in the caller's scope. A leading
    # perform belongs to the outer handler and keeps the caller's mutable
    # bindings, whereas the following try starts only after that perform.
    fn expose_immediate_clause(self, commands: list[Node], routine: Signature, subject: Node) -> list[Node]:
        if (routine.parameters.len() != subject.children.len() or routine.asynchronous or
            routine.measure_group != '' or routine.generics.names.len() != 0):
            return commands
        let names: set[string] = {}
        for parameter in routine.parameters:
            names.add(parameter.value)
        let outer: list[Node] = []
        for command in commands:
            if command.kind not in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] or command.children.len() == 0:
                return commands
            let expression = command.children.get(command.children.len() - 1)
            if expression.kind != 'HandleExpression':
                if command.kind == 'ReturnStatement' or not self.suspension_prefix_expression(expression):
                    return commands
                names.add(command.value)
                outer.append(command)
                continue
            if expression.children.len() != 2:
                return commands
            let call = expression.children.get(0)
            let clause = expression.children.get(1)
            let count = clause.children.len() - 2
            if (call.kind != 'CallExpression' or call.children.len() != 0 or count < 1 or
                clause.children.get(count + 1).children.len() != 0):
                return commands
            let position = routine.parameter_index(call.value)
            if position < 0:
                return commands
            let argument = subject.children.get(position)
            if argument.kind != 'Identifier' or self.local_or_global(argument.value) is StorageSlot:
                return commands
            let callback = self.signatures.get(qualified(self.scope, argument.value))
            if (callback is not Signature or callback.module_name != self.scope or callback.parameters.len() != 0 or
                callback.body.len() != 1 or callback.asynchronous or callback.generics.names.len() != 0 or
                callback.measure_group != '' or callback.return_type != self.node_kind(expression)):
                return commands
            let returned = callback.body.get(0)
            if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                return commands
            let result = returned.children.get(0)
            let request = result
            if (result.kind == 'BinaryExpression' and result.children.get(1).kind == 'IntegerLiteral' and
                self.suspension_value(callback.return_type)):
                request := result.children.get(0)
            if (request.kind != 'PerformExpression' or request.children.len() != 1 or
                self.effect_key(request.children.get(0)) != self.effect_key(clause.children.get(count))):
                return commands
            let body: list[Node] = []
            for index in 0..(count - 1):
                let step = clause.children.get(index)
                if step.kind in ['ForStatement', 'LoopStatement'] and request is result:
                    let binding = self.single_clause_iteration(step)
                    if binding is not Node:
                        return commands
                    step := binding
                if step.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                    if names.contains(step.value) or step.value == command.value:
                        return commands
                    names.add(step.value)
                else if step.kind != 'AssignmentExpression':
                    return commands
                if not self.terminal_clause_value(step):
                    return commands
                body.append(step)
            let tail = clause.children.get(count - 1)
            let wrapped = tail.kind == 'TryStatement' and tail.children.len() == 2 and tail.children.get(1).kind == 'FinallyClause'
            let steps = wrapped ? tail.children.get(0).children : [tail]
            if steps.len() == 0:
                return commands
            let last = steps.get(steps.len() - 1)
            let answer = self.delegated_answer([last])
            if answer is not Node or self.node_kind(answer) != self.node_kind(request) or not self.suspension_input_call(answer):
                return commands
            if steps.len() > 1 and (command.kind != 'ReturnStatement' or body.len() != 0):
                return commands
            for index in 0..(steps.len() - 1):
                let item = steps.get(index)
                if item.kind != 'VariableDeclaration' or names.contains(item.value) or not self.terminal_clause_value(item):
                    return commands
                body.append(item)
            let value = answer
            if result is not request:
                value := Node(result.kind, result.value, result.token, [answer, result.children.get(1)])
            let parts: list[Node] = [...command.children]
            parts.set(parts.len() - 1, value)
            body.append(Node(command.kind, command.value, command.token, parts))
            if wrapped:
                let cleanup = tail.children.get(1)
                if not self.terminal_clause_value(cleanup):
                    return commands
                if command.kind == 'ReturnStatement':
                    let block = Node('Block', '', tail.token, self.expose_forwarded_requests(body, routine))
                    return [...outer, Node(tail.kind, tail.value, tail.token, [block, cleanup])]
                body.append(Node('EffectCleanup', '', cleanup.token, cleanup.children))
            for index in (outer.len() + 1)..commands.len():
                body.append(commands.get(index))
            return [...outer, ...self.expose_forwarded_requests(body, routine)]
        return commands

    # An unconditional break bounds this body to one iteration. A discarded
    # identity resume of a literal has no callback suffix or cleanup.
    fn single_clause_iteration(self, statement: Node) -> Option[Node]:
        let parts = statement.children
        if statement.kind == 'ForStatement':
            let domain = parts.get(1)
            if (domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
                domain.children.get(0).kind != 'IntegerLiteral' or domain.children.get(0).value != '0' or
                domain.children.get(1).kind != 'IntegerLiteral' or not self.positive_loop_count(domain.children.get(1).value)):
                return None
        else if parts.get(0).children.len() != 0:
            return None
        let body = parts.get(parts.len() - 1).children
        if body.len() != 3 or body.get(2).kind != 'BreakStatement':
            return None
        let first = body.get(0)
        if first.kind != 'ResumeExpression' or first.children.len() != 1 or not self.stage_literal(first.children.get(0), {}):
            return None
        let middle = body.get(1)
        if middle.kind != 'VariableDeclaration':
            return None
        let request = middle.children.get(middle.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 1:
            return None
        return middle
