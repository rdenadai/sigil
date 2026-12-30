    # Only ask the outer handler after matching the first literal pattern.
    # Keep the original match in the continuation for guard failure, later
    # arms and normal subject ownership. Neither path re-evaluates a call.
    fn expose_match_gates(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let result: list[Node] = []
        for statement in commands:
            if statement.kind != 'MatchStatement' or statement.children.len() < 2:
                result.append(statement)
                continue
            let subject = statement.children.get(0)
            let arm = statement.children.get(1)
            let pattern = arm.children.get(0)
            let request = arm.children.get(1)
            if (request.kind != 'PerformExpression' or request.children.len() != 1 or
                self.effect_key(request.children.get(0)) != operation or
                pattern.kind not in ['BooleanLiteral', 'IntegerLiteral', 'StringLiteral', 'CharLiteral'] or
                not self.suspension_prefix_expression(subject)):
                result.append(statement)
                continue
            let kind = self.node_kind(subject)
            if kind != 'string' and not self.suspension_value(kind):
                result.append(statement)
                continue
            let selected = self.stage_binding(subject, kind, result, placeholders)
            let yes = Node('BooleanLiteral', 'true', statement.token, [])
            let no = Node('BooleanLiteral', 'false', statement.token, [])
            let fallback = Node('WildcardPattern', '_', statement.token, [])
            let check = Node('MatchExpression', '@match.gate', statement.token, [
                selected, Node('MatchArm', '', arm.token, [pattern, yes]), Node('MatchArm', '', arm.token, [fallback, no])])
            let id = key(check.kind, check.token, check.value)
            placeholders.append(id)
            self.kinds.set(id, Annotation { kind: check.kind, token: check.token, value: check.value, inferred: 'bool' })
            let _ = self.stage_binding(check, 'bool', result, placeholders)
            let parts: list[Node] = [...statement.children]
            parts.set(0, selected)
            result.append(Node(statement.kind, '@match.gated', statement.token, parts))
        return result

    # For an irrefutable first pattern the leading eager guard operand
    # always runs. Save both answers in successive stages. This keeps each
    # resumed subject alive while the guard requests another managed value.
    fn stage_match_subject(self, value: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        let subject = value.children.get(0)
        if (subject.kind != 'PerformExpression' or value.children.len() < 2 or
            self.effect_key(subject.children.get(subject.children.len() - 1)) != operation or
            self.count_effect_requests([value], operation) != 2):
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
