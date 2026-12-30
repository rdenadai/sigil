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
