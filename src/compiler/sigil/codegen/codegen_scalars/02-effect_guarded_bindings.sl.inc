    # A single-iteration callback has no back edge. Evaluate its guard in
    # the entry frame and save the source of an aggregate binding once.
    # Each resume can then bind a complete pattern, including managed rest
    # values, with the same ownership rules as an ordinary declaration.
    fn guarded_callback_iteration(self, clause: Node, handler: Node, active: Node, placeholders: list[string]) -> list[Node]:
        let count = clause.children.len() - 2
        if count < 2:
            return []
        let last = clause.children.get(count - 1)
        let answer = self.delegated_answer([last])
        if answer is not Node or not self.stage_literal(answer, {}):
            return []
        let steps: list[Node] = []
        let index: int64 = 0
        loop index < count - 1:
            let step = clause.children.get(index)
            if step.kind != 'VariableDeclaration' or step.children.len() == 0:
                break
            if not self.suspension_prefix_expression(step.children.get(step.children.len() - 1)):
                return []
            steps.append(step)
            index += 1
        if index >= count - 1:
            return []
        let iteration = clause.children.get(index)
        if (iteration.kind != 'ForStatement' or iteration.children.len() != 3 or
            iteration.children.get(0).children.len() != 1 or iteration.children.get(2).children.len() < 2):
            return []
        let binding = iteration.children.get(0).children.get(0)
        let domain = iteration.children.get(1)
        if binding.kind != 'IdentifierPattern' or domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2:
            return []
        let lower = domain.children.get(0)
        let upper = domain.children.get(1)
        if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
            lower.value != '0' and not self.positive_loop_count(lower.value) or not self.positive_loop_count(upper.value) or
            int64(upper.value) - int64(lower.value) != 1):
            return []
        let body = self.inline_literal_answers(handler, active, iteration.children.get(2).children)
        let first = body.get(0)
        if (first.kind != 'MatchStatement' or not self.suspension_input_call(first) or self.suspension_contains_return(first) or
            first.children.get(0).kind != 'Identifier' or first.children.get(0).value != binding.value):
            return []
        let variable = Node('VariableDeclaration', binding.value, binding.token, [lower])
        let held = self.staged_member(variable, self.node_kind(first.children.get(0)), placeholders)
        let aliases: map[string, Node] = {}
        for position in 0..steps.len():
            let declaration = steps.get(position)
            for statement in body:
                if statement.kind == 'VariableDeclaration' and statement.value == declaration.value:
                    let original = declaration.children.get(declaration.children.len() - 1)
                    let prefix: list[Node] = []
                    let saved = self.stage_binding(original, self.node_kind(declaration), prefix, placeholders)
                    steps.set(position, prefix.get(0))
                    aliases.set(declaration.value, saved)
        steps.append(held)
        let block = Node('Block', '', first.token, [first])
        steps.append(Node('TryStatement', '@effect.prepare', first.token, [block]))
        let operation = self.effect_key(active.children.get(active.children.len() - 2))
        if self.count_effect_requests(body, operation) != 1:
            return []
        let deferred: list[Node] = []
        let resumed = false
        for position in 1..body.len():
            let step = body.get(position)
            if step.kind in ['ContinueStatement', 'BreakStatement'] and position == body.len() - 1:
                continue
            if step.kind in ['ResumeExpression', 'ReturnStatement', 'ContinueStatement', 'BreakStatement']:
                return []
            if self.count_effect_requests([step], operation) > 0:
                steps.append(step)
                for item in deferred:
                    steps.append(item)
                resumed := true
            else if not resumed and step.kind == 'DestructuringDeclaration':
                let source = step.children.get(0)
                if source.kind not in ['TupleLiteral', 'Identifier'] or not self.suspension_input_call(source):
                    return []
                let saved = self.stage_binding(source, self.node_kind(source), steps, placeholders)
                deferred.append(Node(step.kind, step.value, step.token, [saved, step.children.get(1)]))
            else:
                if not resumed and step.kind not in ['VariableDeclaration', 'ConstantDeclaration']:
                    return []
                steps.append(step)
        for position in (index + 1)..(count - 1):
            let step = clause.children.get(position)
            if step.kind != 'CallExpression' or not self.suspension_input_call(step):
                return []
            steps.append(self.mapped_operand(step, aliases))
        steps.append(Node(last.kind, last.value, last.token, [answer]))
        return steps

    # A pure match tail needs only the clause for its subject. Do not
    # install the other multi-shot clauses as direct handlers, or try to
    # stage their unrelated operation types in this continuation.
    fn isolated_match_handler(self, node: Node, kind: string) -> Node:
        let call = node.children.get(0)
        if (node.children.len() < 3 or call.kind != 'CallExpression' or call.children.len() != 0 or
            self.local_or_global(call.value) is StorageSlot):
            return node
        let routine = self.suspension_routine(call, kind)
        if routine is not Signature or routine.parameters.len() != 0 or routine.body.len() == 0:
            return node
        let first = routine.body.get(0)
        if first.kind in ['VariableDeclaration', 'ConstantDeclaration', 'ReturnStatement'] and first.children.len() > 0:
            first := first.children.get(first.children.len() - 1)
        if first.kind not in ['MatchExpression', 'MatchStatement'] or first.children.get(0).kind != 'PerformExpression':
            return node
        let request = first.children.get(0)
        if request.children.len() != 1:
            return node
        for index in 1..first.children.len():
            if not self.suspension_input_call(first.children.get(index)):
                return node
        for index in 1..routine.body.len():
            if not self.suspension_input_call(routine.body.get(index)):
                return node
        let operation = self.effect_key(request.children.get(0))
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if self.effect_key(clause.children.get(clause.children.len() - 2)) == operation:
                return Node(node.kind, node.value, node.token, [call, clause])
        return node

    fn spread_request(self, node: Node, saved: set[string]) -> Option[Node]:
        if node.kind != 'CallExpression' or node.value != 'print' or node.children.len() < 2:
            return None
        for part in node.children:
            if part.kind == 'SpreadExpression' and part.children.len() == 1 and part.children.get(0).kind == 'PerformExpression':
                return part.children.get(0)
            if not self.stage_literal(part, saved):
                return None
        return None

    fn match_length_operand(self, value: Node) -> bool:
        if value.kind == 'BinaryExpression' and value.token.kind == '+':
            return self.match_length_operand(value.children.get(0)) and self.match_length_operand(value.children.get(1))
        if value.kind != 'CastExpression' or value.token.value != 'int32' or value.children.len() != 1:
            return false
        let size = value.children.get(0)
        return (size.kind == 'CallExpression' and size.value == 'len' and size.children.len() == 1 and
                size.children.get(0).kind == 'Identifier' and self.node_kind(size.children.get(0)) in ['string', 'list[string]'] and
                self.signatures.get(qualified(self.scope, 'len')) is None)
