
    # If the request does not consume any bindings, the saved aggregate is
    # enough for each continuation to project the fields independently.
    fn project_bound_inputs(self, commands: list[Node], operation: string, placeholders: list[string], routine: Signature) -> list[Node]:
        let pending: list[Node] = []
        let skip = false
        for pos in 0..commands.len():
            if skip:
                skip := false
                continue
            let step = commands.get(pos)
            if self.paired_record_choice(step, operation, pending, placeholders):
                continue
            if self.optional_match_requests(step, operation, pending, placeholders):
                continue
            if self.coalesced_reply(step, operation, pending, placeholders):
                continue
            if self.project_tuple_operand(step, operation, pending, placeholders):
                continue
            if self.project_match_condition(step, operation, pending, placeholders):
                continue
            if self.project_optional_input(step, operation, pending, placeholders, routine):
                continue
            if self.project_match_inputs(step, operation, pending, placeholders):
                continue
            if (step.kind == 'DestructuringDeclaration' and step.children.len() == 2 and
                pos + 1 < commands.len() and self.count_effect_requests(commands, operation) == 1):
                let source = step.children.get(0)
                let pattern = step.children.get(1)
                let next_step = commands.get(pos + 1)
                if self.project_record_choice(step, next_step, operation, pending, placeholders):
                    skip := true
                    continue
                if (next_step.kind == 'VariableDeclaration' and next_step.children.len() == 1 and
                    next_step.children.get(0).kind == 'PerformExpression' and
                    next_step.children.get(0).children.len() == 1 and
                    ((source.kind == 'TupleLiteral' and pattern.kind == 'TuplePattern') or
                     (source.kind == 'Identifier' and pattern.kind == 'StructPattern' and
                      self.layouts.record_layout(self.node_kind(source)) is LoweredRecord) or
                     (step.value == 'const' and source.kind == 'CallExpression' and pattern.kind == 'StructPattern' and
                      source.value == pattern.value)) and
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
                        if (tuple_value.kind == 'TupleLiteral' and self.suspension_type(self.node_kind(request)) and
                            self.save_spread_values(tuple_value)):
                            # Tuple literal spreads may carry types only on their
                            # expanded operands. Capture those in source order.
                            let fields: list[Node] = []
                            for inner in tuple_value.children:
                                let input = Node('EffectWriteInput', '', inner.token, [inner])
                                fields.append(self.stage_binding(input, self.node_kind(inner), pending, placeholders))
                            let saved = Node(tuple_value.kind, tuple_value.value, tuple_value.token, fields)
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
        let sequence = list_element(self.node_kind(source)) != '' and pattern.kind == 'ListPattern'
        let fields_match = pattern.kind == 'StructPattern' and self.layouts.record_layout(self.node_kind(source)) is LoweredRecord
        if (source.kind == 'Identifier' and (sequence or fields_match) and
            (arm.children.len() == 2 and (path.len() != 0 or step.kind != 'ReturnStatement') or
             arm.children.len() == 3 and arm.children.get(1).kind == 'PerformExpression')):
            let request = self.match_spread_action(arm.children.get(1), pattern)
            if request is not Node or self.effect_key(request.children.get(0)) != operation:
                return false
            let snapshot = sequence ? Node('EffectListSnapshot', '', source.token, [source]) : source
            let held = self.stage_binding(snapshot, self.node_kind(source), pending, placeholders)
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

    # Lift the subject of a match to the same frame as an ordinary
    # optional expression. Capture earlier call arguments, while later
    # arguments belong to each invocation of the continuation.
    fn project_optional_input(self, step: Node, operation: string, pending: list[Node], placeholders: list[string], routine: Signature) -> bool:
        if step.kind != 'ReturnStatement' or step.children.len() != 1 or self.count_effect_requests([step], operation) != 1:
            return false
        let value = step.children.get(0)
        let index: int64 = 0
        let part = value
        if value.kind == 'CallExpression':
            loop index < value.children.len() and self.count_effect_requests([value.children.get(index)], operation) == 0:
                let input = value.children.get(index)
                if not self.suspension_type(self.node_kind(input)) or not self.suspension_input_call(input):
                    return false
                index += 1
            if index == value.children.len():
                return false
            part := value.children.get(index)
        let source = part
        if part.kind == 'MatchExpression':
            source := part.children.get(0)
        else:
            if value.kind != 'CallExpression' or part.kind != 'LogicalExpression' or part.token.value not in ['and', 'or']:
                return false
            let left = part.children.get(0)
            if left.kind == 'BooleanLiteral' and left.value == (part.token.value == 'and' ? 'true' : 'false'):
                source := part.children.get(1)
        let fallback = self.suspension_fallback(source, {}, routine=routine)
        if fallback is not Node or fallback.kind != 'SafeMemberExpression' or not self.suspension_type(self.node_kind(source)):
            return false
        let fields: list[Node] = [...value.children]
        for pos in 0..index:
            let input = fields.get(pos)
            let capture = Node('EffectWriteInput', '', input.token, [input])
            fields.set(pos, self.stage_binding(capture, self.node_kind(input), pending, placeholders))
        let projected = self.stage_binding(source, self.node_kind(source), pending, placeholders)
        if part.kind == 'MatchExpression':
            let children: list[Node] = [...part.children]
            children.set(0, projected)
            projected := Node(part.kind, part.value, part.token, children)
        if value.kind == 'CallExpression':
            fields.set(index, projected)
            projected := Node(value.kind, value.value, value.token, fields)
        pending.append(Node(step.kind, step.value, step.token, [projected]))
        return true

    fn suspended_condition(self, flag: Node, routine: Signature, used: set[string]) -> bool:
        let index = routine.parameter_index(flag.value)
        if index >= 0:
            return routine.parameter_types.get(index) == 'bool'
        return flag.value.starts_with('@suspended.field.') and used.contains(flag.value) and self.node_kind(flag) == 'bool'

    fn condition_slot(self, suspension: EffectSuspension, flag: Node) -> int64:
        for index in 0..suspension.bindings.len():
            if suspension.bindings.get(index).value == flag.value:
                return suspension.computation.parameters.len() + index
        return suspension.computation.parameter_index(flag.value)

    # An irrefutable identifier pattern can provide a leading condition
    # before an optional argument. Save the subject and that comparison
    # once; the resumed match still introduces its own scoped binding.
    fn project_match_condition(self, step: Node, operation: string, pending: list[Node], placeholders: list[string]) -> bool:
        if step.kind != 'ReturnStatement' or step.children.len() != 1 or self.count_effect_requests([step], operation) != 1:
            return false
        let expr = step.children.get(0)
        if expr.kind != 'MatchExpression' or expr.children.len() < 3:
            return false
        let subject = expr.children.get(0)
        let arm = expr.children.get(1)
        if arm.children.len() != 3 or arm.children.get(0).kind != 'IdentifierPattern':
            return false
        let pattern = arm.children.get(0)
        let test = arm.children.get(1)
        let guard = test.kind == 'CallExpression' and test.children.len() == 1 ? test.children.get(0) : test
        if guard.kind != 'LogicalExpression' or guard.token.value not in ['and', 'or']:
            return false
        let left = guard.children.get(0)
        let right = guard.children.get(1)
        if (left.kind != 'LogicalExpression' or left.token.value not in ['>', '<', '>=', '<=', '==', '!='] or
            left.children.get(1).kind != 'IntegerLiteral' or not self.suspension_type(self.node_kind(subject)) or
            self.suspension_fallback(right, {}) is not Node or self.count_effect_requests([right], operation) != 1):
            return false
        let read = left.children.get(0)
        let bound = read
        if read.kind == 'CallExpression' and self.pure_guard_operand(read):
            bound := read.children.get(0)
        if bound.kind != 'Identifier' or bound.value != pattern.value:
            return false
        let staged = Node('EffectWriteInput', '', subject.token, [subject])
        let held = self.stage_binding(staged, self.node_kind(subject), pending, placeholders)
        let input = read is bound ? held : Node(read.kind, read.value, read.token, [held])
        let comparison = Node(left.kind, left.value, left.token, [input, left.children.get(1)])
        let flag = self.stage_binding(Node('EffectWriteInput', '', left.token, [comparison]), 'bool', pending, placeholders)
        let condition = Node(guard.kind, guard.value, guard.token, [flag, right])
        let answer = self.stage_binding(condition, 'bool', pending, placeholders)
        let replacement = test is guard ? answer : Node(test.kind, test.value, test.token, [answer])
        let fields: list[Node] = [...expr.children]
        fields.set(0, held)
        fields.set(1, Node(arm.kind, arm.value, arm.token, [pattern, replacement, arm.children.get(2)]))
        let resumed = Node(expr.kind, expr.value, expr.token, fields)
        pending.append(Node(step.kind, step.value, step.token, [resumed]))
        return true

    # An exhaustive, single-arm tuple match has no failure path. Evaluate
    # its bound left operand while the tuple is live, before dispatch. The
    # callback needs only that value and the answer, not the rest binding.
    fn project_tuple_operand(self, step: Node, operation: string, pending: list[Node], placeholders: list[string]) -> bool:
        if step.kind != 'ReturnStatement' or step.children.len() != 1:
            return false
        let expr = step.children.get(0)
        if expr.kind != 'MatchExpression' or expr.children.len() != 2 or not fixed_tuple_kind(self.node_kind(expr.children.get(0))):
            return false
        let arm = expr.children.get(1)
        if arm.children.len() != 2 or arm.children.get(0).kind != 'TuplePattern':
            return false
        let action = arm.children.get(1)
        if action.kind != 'BinaryExpression' or action.children.len() != 2 or self.count_effect_requests([expr], operation) != 1:
            return false
        let left = action.children.get(0)
        let request = action.children.get(1)
        let kind = self.node_kind(left)
        if (request.kind != 'PerformExpression' or self.effect_key(request.children.get(request.children.len() - 1)) != operation or
            not signed(kind) or kind != self.node_kind(expr) or kind != self.node_kind(action)):
            return false
        let prefix = Node(arm.kind, arm.value, arm.token, [arm.children.get(0), left])
        let matched = Node(expr.kind, expr.value, expr.token, [expr.children.get(0), prefix])
        let held = self.stage_binding(Node('EffectWriteInput', '', expr.token, [matched]), kind, pending, placeholders)
        let resumed = Node(action.kind, action.value, action.token, [held, request])
        pending.append(Node(step.kind, step.value, step.token, [resumed]))
        return true

    # Matrix writes mutate shared storage and therefore stay in the body
    # between requests. Never replay a write on the later continuation.
    fn matrix_stage(self, node: Node, name: string) -> bool:
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1:
            return false
        let member = node.children.get(0)
        if member.kind != 'CallExpression' or member.value != name:
            return false
        let info = self.kinds.get(key(member.kind, member.token, member.value))
        if info is not Annotation or info.reference_module != '@matrix-member':
            return false
        for arg in member.children:
            if not self.suspension_input_call(arg):
                return false
        return true

    fn save_spread_values(self, source: Node) -> bool:
        for field in source.children:
            if not self.suspension_type(self.node_kind(field)) or not self.suspension_input_call(field):
                return false
        return true

    fn match_spread_action(self, action: Node, pattern: Node) -> Option[Node]:
        let node = action
        loop node.kind in ['CallExpression', 'CastExpression'] and node.children.len() == 1:
            node := node.children.get(0)
        if node.kind not in ['ListLiteral', 'RecordLiteral']:
            return self.match_action_request(action)
        for part in node.children:
            let field = part.kind in ['SpreadExpression', 'NamedArgument'] ? part.children.get(0) : part
            if field.kind == 'PerformExpression' and field.children.len() == 1:
                return field
            if (part.kind == 'SpreadExpression' and pattern.kind == 'ListPattern' and field.kind == 'Identifier' and
                pattern.children.len() > 0 and pattern.children.get(pattern.children.len() - 1).kind == 'RestPattern' and
                pattern.children.get(pattern.children.len() - 1).value == field.value):
                continue
            if (field.kind != 'Identifier' or not fixed_tuple_kind(self.node_kind(field)) and
                self.layouts.record_layout(self.node_kind(field)) is not LoweredRecord):
                return None
        return None
