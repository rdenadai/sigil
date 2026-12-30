    # A partial handler resumes a callback which performs an operation
    # outside the handler. Split at that second operation, including the
    # arithmetic after it, before evaluating the next loop iteration.
    fn forwarded_range_requests(self, callback: Signature, clause: Node, returned: Node,
                                placeholders: list[string]) -> list[Node]:
        let original = [returned]
        if callback.body.len() != 2 or clause.children.len() != 4:
            return original
        let binding = callback.body.get(0)
        let completed = callback.body.get(1)
        let repeat_loop = clause.children.get(0)
        let finish = clause.children.get(1)
        if (binding.kind != 'VariableDeclaration' or completed.kind != 'ReturnStatement' or
            completed.children.len() != 1 or repeat_loop.kind != 'ForStatement' or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or
            not self.suspension_input_call(finish.children.get(0))):
            return original
        let initial = binding.children.get(binding.children.len() - 1)
        if (initial.kind != 'PerformExpression' or initial.children.len() != 1 or
            self.effect_key(initial.children.get(0)) != self.effect_key(clause.children.get(2))):
            return original
        let suffix = completed.children.get(0)
        let next = suffix
        if suffix.kind == 'BinaryExpression' and suffix.children.get(0).kind == 'Identifier' and suffix.children.get(0).value == binding.value:
            next := suffix.children.get(1)
        if (next.kind != 'PerformExpression' or next.children.len() == 0 or
            self.effect_key(next.children.get(next.children.len() - 1)) == self.effect_key(initial.children.get(0))):
            return original
        for index in 0..(next.children.len() - 1):
            let input = next.children.get(index)
            if input.kind != 'Identifier' or input.value != binding.value:
                return original
        let values = self.literal_resume_indices(repeat_loop)
        if values.len() == 0:
            return original
        let commands: list[Node] = []
        for value in values:
            let id = key(value.kind, value.token, value.value)
            if self.kinds.get(id) is None:
                placeholders.append(id)
                self.kinds.set(id, Annotation { kind: value.kind, token: value.token, value: value.value,
                                                inferred: self.node_kind(binding) })
            let expression = self.replace_lambda_parameter(suffix, binding.value, value)
            let _ = self.stage_binding(expression, callback.return_type, commands, placeholders)
        commands.append(finish)
        return commands

    # Enumerate a small literal range, or select the unique integer reached
    # by a single equality guard. A large guarded range needs only one site.
    fn literal_resume_indices(self, repeat_loop: Node) -> list[Node]:
        let loop_names = repeat_loop.children.get(0).children
        let source = repeat_loop.children.get(1)
        let body = repeat_loop.children.get(2).children
        if (loop_names.len() != 1 or loop_names.get(0).kind != 'IdentifierPattern' or body.len() != 1 or
            source.children.len() < 2):
            return []
        let name = loop_names.get(0).value
        let lower = source.children.get(0)
        let upper = source.children.get(1)
        if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
            lower.value != '0' and not self.positive_loop_count(lower.value) or
            not self.positive_loop_count(upper.value) or int64(lower.value) >= int64(upper.value)):
            return []
        if source.kind == 'CallExpression':
            if (not self.inline_range(source) or source.children.len() != 3 or
                source.children.get(2).kind != 'IntegerLiteral' or source.children.get(2).value != '1'):
                return []
        else if source.kind != 'RangeExpression' or source.value != '..' or source.children.len() != 2:
            return []
        let action = body.get(0)
        let selected: list[Node] = []
        if action.kind == 'ConditionalStatement' and action.children.len() == 1:
            let branch = action.children.get(0)
            let condition = branch.children.get(0)
            let guarded = branch.children.get(1).children
            if guarded.len() != 1 or not self.literal_index_test(condition, name):
                return []
            action := guarded.get(0)
            let index = condition.children.get(1)
            if (index.value != '0' and not self.positive_loop_count(index.value) or
                int64(index.value) < int64(lower.value) or int64(index.value) >= int64(upper.value)):
                return []
            selected.append(index)
        else if int64(upper.value) - int64(lower.value) <= 8:
            for index in int64(lower.value)..int64(upper.value):
                selected.append(Node(lower.kind, `{index}`, lower.token, []))
        if (action.kind != 'ResumeExpression' or action.children.len() != 1 or
            action.children.get(0).kind != 'Identifier' or action.children.get(0).value != name):
            return []
        return selected

    # The loop belongs to a partial handler. A discarded resume runs the
    # callback's remaining prints before advancing to the next element.
    # The enclosing return is independent of the discarded callback result.
    fn forwarded_collection_loop(self, callback: Signature, clause: Node, returned: Node) -> list[Node]:
        let original = [returned]
        if callback.body.len() != 3 or clause.children.len() != 4:
            return original
        let binding = callback.body.get(0)
        let echo = callback.body.get(1)
        let completed = callback.body.get(2)
        let iteration = clause.children.get(0)
        let finish = clause.children.get(1)
        if (binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or completed.kind != 'ReturnStatement' or
            completed.children.len() != 1 or completed.children.get(0).kind != 'Identifier' or
            completed.children.get(0).value != binding.value or echo.kind != 'CallExpression' or echo.value != 'print' or
            echo.children.len() != 1 or echo.children.get(0).kind != 'Identifier' or echo.children.get(0).value != binding.value or
            self.signatures.get(qualified(self.scope, 'print')) is Signature or iteration.kind != 'ForStatement' or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or finish.children.get(0).kind != 'IntegerLiteral'):
            return original
        let first = binding.children.get(binding.children.len() - 1)
        if (first.kind != 'PerformExpression' or first.children.len() != 1 or
            self.effect_key(first.children.get(0)) != self.effect_key(clause.children.get(2)) or
            self.fold_element(self.node_kind(iteration.children.get(1))) != 'bool'):
            return original
        let block = iteration.children.get(2)
        let body = block.children
        let guard: Option[Node] = None
        if body.len() == 1 and body.get(0).kind == 'ConditionalStatement' and body.get(0).children.len() == 1:
            let branch = body.get(0).children.get(0)
            guard := branch
            body := branch.children.get(1).children
        if body.len() < 2 or body.get(0).kind != 'VariableDeclaration':
            return original
        let item = body.get(0)
        let next = item.children.get(item.children.len() - 1)
        if (next.kind != 'PerformExpression' or next.children.len() != 1 or
            self.effect_key(next.children.get(0)) == self.effect_key(first.children.get(0))):
            return original
        let last = body.len() - 1
        let stopped = body.get(last).kind == 'BreakStatement'
        if stopped or body.get(last).kind == 'ContinueStatement':
            last -= 1
        let action = body.get(last)
        if (action.kind != 'ResumeExpression' or action.children.len() != 1 or action.children.get(0).kind != 'Identifier' or
            action.children.get(0).value != item.value or self.node_kind(item) != self.node_kind(binding)):
            return original
        let commands = [item]
        for index in 1..last:
            let command = body.get(index)
            if (command.kind != 'CallExpression' or command.value != 'print' or command.children.len() != 1 or
                command.children.get(0).kind != 'Identifier'):
                return original
            commands.append(command)
        commands.append(Node(echo.kind, echo.value, echo.token, [action.children.get(0)]))
        if guard is Node:
            let nested = Node('Block', '', guard.token, commands)
            let arm = Node(guard.kind, guard.value, guard.token, [guard.children.get(0), nested])
            commands := [Node('ConditionalStatement', '', guard.token, [arm])]
        let transformed = Node(block.kind, block.value, block.token, commands)
        let parts = [iteration.children.get(0), iteration.children.get(1), transformed]
        let seed = Node('EffectLoopResult', stopped ? '@stop' : '@result', finish.token, finish.children)
        return [seed, Node(iteration.kind, iteration.value, iteration.token, parts), finish]
