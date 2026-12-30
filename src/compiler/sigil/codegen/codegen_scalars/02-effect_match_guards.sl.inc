    # Only ask the outer handler after matching the first pattern and its
    # leading short-circuit test. A list pattern sees a shallow copy of the
    # sequence, so the handler cannot invalidate its bindings during resume.
    # Keep the original match in the continuation for guard failure, later
    # arms and normal subject ownership. Neither path re-evaluates a call.
    fn expose_match_gates(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let result: list[Node] = []
        for statement in commands:
            if statement.kind == 'ConditionalStatement':
                result.append(self.stage_condition_operand(statement, operation, result, placeholders))
                continue
            if statement.kind != 'MatchStatement' or statement.children.len() < 2:
                result.append(statement)
                continue
            let subject = statement.children.get(0)
            let arm = statement.children.get(1)
            let pattern = arm.children.get(0)
            let guard = arm.children.get(1)
            let action = arm.children.get(arm.children.len() - 1)
            let body_gate = action.kind == 'PerformExpression'
            let request = body_gate ? action : self.gated_operation(guard)
            if (not body_gate and arm.children.len() != 3 or request is not Node or request.children.len() != 1 or
                body_gate and arm.children.len() == 3 and not self.pure_guard_operand(guard) or
                self.effect_key(request.children.get(0)) != operation or
                self.count_effect_requests([statement], operation) != 1 or
                not self.suspension_prefix_expression(subject)):
                result.append(statement)
                continue
            let kind = self.node_kind(subject)
            let input = subject
            if pattern.kind == 'ListPattern' and kind == 'list[string]':
                input := Node('EffectListSnapshot', '', subject.token, [subject])
            else if (pattern.kind not in ['BooleanLiteral', 'IntegerLiteral', 'StringLiteral', 'CharLiteral'] and
                     not (pattern.kind == 'IdentifierPattern' and kind == 'string') or
                     kind != 'string' and not self.suspension_value(kind)):
                result.append(statement)
                continue
            let selected = self.stage_binding(input, kind, result, placeholders)
            let yes = Node('BooleanLiteral', 'true', statement.token, [])
            let no = Node('BooleanLiteral', 'false', statement.token, [])
            if body_gate and arm.children.len() == 3:
                yes := guard
            else if guard.kind == 'LogicalExpression' and guard.token.value in ['and', 'or']:
                let test = guard.children.get(0)
                if guard.token.value == 'or':
                    yes := Node('TernaryExpression', '@match.or', guard.token, [test, no, yes])
                    let tag = key(yes.kind, yes.token, yes.value)
                    placeholders.append(tag)
                    self.kinds.set(tag, Annotation { kind: yes.kind, token: yes.token, value: yes.value, inferred: 'bool' })
                else:
                    yes := test
            let fallback = Node('WildcardPattern', '_', statement.token, [])
            let check = Node('MatchExpression', '@match.gate', statement.token, [
                selected, Node('MatchArm', '', arm.token, [pattern, yes]), Node('MatchArm', '', arm.token, [fallback, no])])
            let id = key(check.kind, check.token, check.value)
            placeholders.append(id)
            self.kinds.set(id, Annotation { kind: check.kind, token: check.token, value: check.value, inferred: 'bool' })
            let _ = self.stage_binding(check, 'bool', result, placeholders)
            let parts: list[Node] = [...statement.children]
            parts.set(0, selected)
            let mode = body_gate ? '@match.action' : '@match.gated'
            result.append(Node(statement.kind, mode, statement.token, parts))
        return result

    # For an irrefutable first pattern the leading eager guard operand
    # always runs. Save both answers in successive stages. This keeps each
    # resumed subject alive while the guard requests another managed value.
    fn stage_match_subject(self, value: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        let subject = value.children.get(0)
        if (subject.kind != 'PerformExpression' or value.children.len() < 2 or
            self.effect_key(subject.children.get(subject.children.len() - 1)) != operation or
            not self.suspension_type(self.node_kind(subject))):
            return None
        let count = self.count_effect_requests([value], operation)
        if count == 1:
            let saved: list[Node] = [...value.children]
            saved.set(0, self.stage_binding(subject, self.node_kind(subject), pending, placeholders))
            return Node(value.kind, value.value, value.token, saved)
        if count != 2:
            return None
        let arm = value.children.get(1)
        let pattern = arm.children.get(0)
        if arm.children.len() != 3 or pattern.kind not in ['IdentifierPattern', 'WildcardPattern']:
            return None
        let annotation = self.kinds.get(key(pattern.kind, pattern.token, pattern.value))
        if annotation is Annotation and (annotation.selects_member or annotation.variant != ''):
            return None
        let kind = self.node_kind(subject)
        if not self.suspension_type(kind):
            return None
        let selected = self.stage_binding(subject, kind, pending, placeholders)
        let guard = self.stage_guard_operand(arm.children.get(1), operation, pattern.value, pending, placeholders)
        if guard is not Node:
            return None
        let parts: list[Node] = [...value.children]
        parts.set(0, selected)
        parts.set(1, Node(arm.kind, arm.value, arm.token, [pattern, guard, arm.children.get(2)]))
        return Node(value.kind, value.value, value.token, parts)

    fn stage_guard_operand(self, operand: Node, operation: string, name: string,
                           pending: list[Node], placeholders: list[string]) -> Option[Node]:
        if operand.kind == 'PerformExpression':
            let reference = operand.children.len() - 1
            if self.effect_key(operand.children.get(reference)) != operation:
                return None
            for index in 0..reference:
                if not self.stage_literal(operand.children.get(index), {}):
                    return None
            return self.stage_binding(operand, self.node_kind(operand), pending, placeholders)
        if operand.kind not in ['LogicalExpression', 'JunctionLiteral', 'Parenthesized']:
            return None
        let parts: list[Node] = [...operand.children]
        for index in 0..parts.len():
            let part = parts.get(index)
            if operand.kind == 'JunctionLiteral' and (
                self.stage_literal(part, {}) or (part.kind == 'Identifier' and part.value == name)):
                continue
            let replacement = self.stage_guard_operand(part, operation, name, pending, placeholders)
            if replacement is not Node:
                return None
            parts.set(index, replacement)
            return Node(operand.kind, operand.value, operand.token, parts)
        return None

    fn gated_operation(self, guard: Node) -> Option[Node]:
        if guard.kind == 'PerformExpression':
            return guard
        if guard.kind == 'UnaryExpression' and guard.children.get(0).kind == 'PerformExpression':
            return guard.children.get(0)
        if guard.kind != 'LogicalExpression' or guard.children.len() != 2:
            return None
        let left = guard.children.get(0)
        if guard.token.value not in ['and', 'or']:
            return left.kind == 'PerformExpression' ? left : None
        let right = guard.children.get(1)
        if right.kind != 'PerformExpression' or not self.pure_guard_operand(left):
            return None
        return right

    fn pure_guard_operand(self, node: Node) -> bool:
        if node.kind == 'CallExpression':
            return (node.value == 'len' and node.children.len() == 1 and node.children.get(0).kind == 'Identifier' and
                    self.node_kind(node.children.get(0)) == 'string' and self.signatures.get(qualified(self.scope, node.value)) is None)
        if node.kind == 'LogicalExpression':
            return self.pure_guard_operand(node.children.get(0)) and self.pure_guard_operand(node.children.get(1))
        return self.stage_literal(node, {})

    fn gated_request(self, statement: Node) -> Option[Node]:
        let arm = statement.children.get(1)
        if statement.value == '@match.action':
            return arm.children.get(arm.children.len() - 1)
        return self.gated_operation(arm.children.get(1))

    # Capture the left operand of a comparison before evaluating its
    # effectful right operand. Only bypass a leading, literal false branch.
    fn stage_condition_operand(self, statement: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Node:
        let parts: list[Node] = [...statement.children]
        for index in 0..parts.len():
            let branch = parts.get(index)
            if branch.kind == 'ElseStatement':
                break
            let test = branch.children.get(0)
            if test.kind == 'BooleanLiteral' and test.value == 'false':
                continue
            if (test.kind != 'LogicalExpression' or test.token.value not in ['==', '!=', '<', '>', '<=', '>='] or
                test.children.len() != 2):
                break
            let left = test.children.get(0)
            let request = test.children.get(1)
            if (left.kind != 'CallExpression' or not self.suspension_input_call(left) or
                not self.suspension_value(self.node_kind(left)) or request.kind != 'PerformExpression' or
                self.effect_key(request.children.get(request.children.len() - 1)) != operation):
                break
            let saved = self.stage_binding(left, self.node_kind(left), pending, placeholders)
            let condition = Node(test.kind, test.value, test.token, [saved, request])
            parts.set(index, Node(branch.kind, branch.value, branch.token, [condition, branch.children.get(1)]))
            return Node(statement.kind, statement.value, statement.token, parts)
        return statement
