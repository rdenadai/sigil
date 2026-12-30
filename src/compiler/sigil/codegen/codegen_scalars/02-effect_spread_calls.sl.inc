
    # If the request does not consume any bindings, the saved aggregate is
    # enough for each continuation to project the fields independently.
    fn project_bound_inputs(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let pending: list[Node] = []
        let skip = false
        for pos in 0..commands.len():
            if skip:
                skip := false
                continue
            let step = commands.get(pos)
            if self.project_match_inputs(step, operation, pending, placeholders):
                continue
            if (step.kind == 'DestructuringDeclaration' and step.value == 'const' and step.children.len() == 2 and
                pos + 1 < commands.len() and self.count_effect_requests(commands, operation) == 1):
                let source = step.children.get(0)
                let pattern = step.children.get(1)
                let next_step = commands.get(pos + 1)
                if (next_step.kind == 'VariableDeclaration' and next_step.children.len() == 1 and
                    next_step.children.get(0).kind == 'PerformExpression' and
                    next_step.children.get(0).children.get(0).children.len() == 1 and
                    ((source.kind == 'TupleLiteral' and pattern.kind == 'TuplePattern') or
                     (source.kind == 'CallExpression' and pattern.kind == 'StructPattern' and source.value == pattern.value)) and
                    self.suspension_type(self.node_kind(source))):
                    let input = Node('EffectWriteInput', '', source.token, [source])
                    let saved = self.stage_binding(input, self.node_kind(source), pending, placeholders)
                    pending.append(next_step)
                    pending.append(Node(step.kind, step.value, step.token, [saved, pattern]))
                    skip := true
                    continue
            if step.kind == 'ReturnStatement' and step.children.len() == 1:
                let call = step.children.get(0)
                if call.kind == 'CallExpression' and call.children.len() == 2:
                    let spread = call.children.get(0)
                    let request = call.children.get(1)
                    if (spread.kind == 'SpreadExpression' and spread.children.len() == 1 and
                        request.kind == 'PerformExpression' and self.count_effect_requests([call], operation) == 1):
                        let tuple_value = spread.children.get(0)
                        if (tuple_value.kind == 'TupleLiteral' and self.suspension_type(self.node_kind(tuple_value)) and
                            self.suspension_type(self.node_kind(request))):
                            let input = Node('EffectWriteInput', '', tuple_value.token, [tuple_value])
                            let saved = self.stage_binding(input, self.node_kind(tuple_value), pending, placeholders)
                            let answer = self.stage_binding(request, self.node_kind(request), pending, placeholders)
                            let unpack = Node(spread.kind, spread.value, spread.token, [saved])
                            let resumed = Node(call.kind, call.value, call.token, [unpack, answer])
                            pending.append(Node(step.kind, step.value, step.token, [resumed]))
                            continue
            pending.append(step)
        return pending

    # A match inside a call, collection or destructuring source still
    # suspends on the selected arm only. Keep its surrounding expression
    # in the continuation. Do not walk past an unevaluated argument.
    fn project_match_inputs(self, step: Node, operation: string, pending: list[Node], placeholders: list[string]) -> bool:
        if (step.kind not in ['VariableDeclaration', 'ReturnStatement', 'DestructuringDeclaration', 'DestructuringAssignment'] or
            step.children.len() == 0 or self.count_effect_requests([step], operation) != 1):
            return false
        let index = step.kind.starts_with('Destructuring') ? 0 : step.children.len() - 1
        let path: list[Node] = []
        let slots: list[int64] = []
        let expr = step.children.get(index)
        loop expr.kind in ['CallExpression', 'SpreadExpression', 'TupleLiteral', 'ListLiteral']:
            let slot: int64 = 0
            loop slot < expr.children.len() and self.count_effect_requests([expr.children.get(slot)], operation) == 0:
                if expr.children.get(slot).kind not in ['IntegerLiteral', 'BooleanLiteral', 'StringLiteral']:
                    return false
                slot += 1
            if slot == expr.children.len():
                return false
            path.append(expr)
            slots.append(slot)
            expr := expr.children.get(slot)
        if expr.kind != 'MatchExpression' or expr.children.len() < 3:
            return false
        let source = expr.children.get(0)
        let arm = expr.children.get(1)
        let pattern = arm.children.get(0)
        let answer: Option[Node] = None
        let parts: list[Node] = [...expr.children]
        if (source.kind == 'IntegerLiteral' and pattern.kind == source.kind and pattern.value == source.value and
            arm.children.len() == 3 and arm.children.get(1).kind == 'PerformExpression' and arm.children.get(1).children.len() == 1):
            answer := self.stage_binding(arm.children.get(1), 'bool', pending, placeholders)
        if (source.kind == 'Identifier' and self.node_kind(source) == 'list[string]' and pattern.kind == 'ListPattern' and
            (arm.children.len() == 2 and (path.len() != 0 or step.kind != 'ReturnStatement') or
             arm.children.len() == 3 and arm.children.get(1).kind == 'PerformExpression')):
            let request = self.match_action_request(arm.children.get(1))
            if request is not Node or self.effect_key(request.children.get(0)) != operation:
                return false
            let snapshot = Node('EffectListSnapshot', '', source.token, [source])
            let held = self.stage_binding(snapshot, 'list[string]', pending, placeholders)
            parts.set(0, held)
            let yes = Node('BooleanLiteral', 'true', arm.token, [])
            let no = Node('BooleanLiteral', 'false', arm.token, [])
            let wildcard = Node('WildcardPattern', '_', arm.token, [])
            let check = Node('MatchExpression', '@match.gate', expr.token, [
                held, Node('MatchArm', '', arm.token, [pattern, yes]), Node('MatchArm', '', arm.token, [wildcard, no])])
            let site = key(check.kind, check.token, check.value)
            placeholders.append(site)
            self.kinds.set(site, Annotation { kind: check.kind, token: check.token, value: check.value, inferred: 'bool' })
            let _ = self.stage_binding(check, 'bool', pending, placeholders)
            answer := self.gated_answer(request, pending, placeholders)
        if answer is not Node:
            return false
        let answers: map[string, Node] = {}
        answers.set(operation, answer)
        parts.set(1, self.replace_literal_answer(arm, answers))
        let rebuilt = Node(expr.kind, expr.value, expr.token, parts)
        let depth = path.len()
        loop depth > 0:
            depth -= 1
            let parent = path.get(depth)
            let fields: list[Node] = [...parent.children]
            fields.set(slots.get(depth), rebuilt)
            rebuilt := Node(parent.kind, parent.value, parent.token, fields)
        let children: list[Node] = [...step.children]
        children.set(index, rebuilt)
        pending.append(Node(step.kind, step.value, step.token, children))
        return true
