    # Only ask the outer handler after matching the first pattern and its
    # leading short-circuit test. A list pattern sees a shallow copy of the
    # sequence, so the handler cannot invalidate its bindings during resume.
    # Keep the original match in the continuation for guard failure, later
    # arms and normal subject ownership. Neither path re-evaluates a call.
    fn expose_match_gates(self, commands: list[Node], operation: string, placeholders: list[string], routine: Signature, invocation: Node) -> list[Node]:
        let result: list[Node] = []
        let supplied = self.expose_optional_parameters(commands, operation, placeholders, routine, invocation)
        let grouped = self.common_type_request(self.project_bound_inputs(supplied, operation, placeholders, routine), operation, placeholders)
        let selected_body = self.select_guard_branch(grouped, routine, invocation)
        let items = self.match_item_fold(selected_body, operation, placeholders)
        if items.len() != 0:
            return items
        for raw in self.expand_guard_iterations(self.counted_match(selected_body), operation, placeholders):
            let statement = raw
            if statement.kind == 'ReturnStatement' and self.stage_choice_call(statement, operation, result, placeholders):
                continue
            if statement.kind == 'ReturnStatement' and self.returned_match_gate(statement, operation, result, placeholders):
                continue
            if statement.kind in ['ForStatement', 'ConditionalStatement'] and self.eager_echo_scope(statement, operation, result, placeholders):
                continue
            if statement.kind == 'DestructuringDeclaration' and self.save_tuple_fields(statement, result, placeholders):
                continue
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration'] and statement.children.len() != 0:
                let last = statement.children.len() - 1
                let value = statement.children.get(last)
                let request = self.direct_request_call(value, operation)
                if request is None and value.kind == 'LogicalExpression' and value.token.value in ['and', 'or']:
                    let right = value.children.get(1)
                    if (right.kind == 'PerformExpression' and self.effect_key(right.children.get(right.children.len() - 1)) == operation and
                        self.literal_truth(value.children.get(0)) == (value.token.value == 'and' ? 'true' : 'false')):
                        request := right
                if request is Node:
                    let fields: list[Node] = [...statement.children]
                    fields.set(last, request)
                    statement := Node(statement.kind, statement.value, statement.token, fields)
            if (statement.kind == 'AssertStatement' and statement.children.len() == 2 and
                self.count_effect_requests([statement.children.get(0)], operation) == 1):
                let check = self.stage_binding(statement.children.get(0), 'bool', result, placeholders)
                result.append(Node(statement.kind, statement.value, statement.token, [check, statement.children.get(1)]))
                continue
            if statement.kind == 'ConditionalStatement':
                result.append(self.stage_condition_operand(statement, operation, result, placeholders))
                continue
            if statement.kind != 'MatchStatement' or statement.children.len() < 2:
                result.append(statement)
                continue
            statement := self.expose_arm_request(statement, operation)
            let subject = statement.children.get(0)
            let arm = statement.children.get(1)
            let pattern = arm.children.get(0)
            if (subject.kind == 'CoalesceExpression' and subject.children.get(0).kind == 'SafeMemberExpression' and
                self.count_effect_requests([subject], operation) == 1 and self.count_effect_requests([statement], operation) == 1):
                let parts: list[Node] = [...statement.children]
                parts.set(0, self.stage_binding(subject, self.node_kind(subject), result, placeholders))
                result.append(Node(statement.kind, statement.value, statement.token, parts))
                continue
            let guard = arm.children.get(1)
            let action = arm.children.get(arm.children.len() - 1)
            if arm.children.len() == 3 and subject.kind in ['IntegerLiteral', 'BooleanLiteral'] and pattern.kind == subject.kind and pattern.value == subject.value:
                let staged = self.stage_safe_guard(guard, operation, result, placeholders)
                if staged is Node:
                    let changed: list[Node] = [...statement.children]
                    changed.set(1, Node(arm.kind, arm.value, arm.token, [pattern, staged, action]))
                    result.append(Node(statement.kind, statement.value, statement.token, changed))
                    continue
            if arm.children.len() == 3 and self.nonempty_match_guard(statement, operation, result, placeholders):
                continue
            if arm.children.len() == 3 and self.paired_guard(statement, operation, result, placeholders):
                continue
            if (arm.children.len() == 3 and subject.kind == 'IntegerLiteral' and pattern.kind == subject.kind and
                subject.value == pattern.value and guard.kind == 'BooleanLiteral' and guard.value == 'true' and
                action.kind == 'CoalesceExpression' and action.children.get(0).kind == 'Identifier' and
                action.children.get(1).kind == 'PerformExpression' and self.count_effect_requests([action], operation) == 1):
                let _ = self.stage_binding(action, self.node_kind(action), result, placeholders)
                continue
            let projected = self.match_action_request(action)
            let body_gate = action.kind == 'PerformExpression' or pattern.kind == 'ListPattern' and projected is Node
            let request = body_gate ? projected : self.gated_operation(guard)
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
            else if pattern.kind == 'StructPattern' and self.layouts.record_layout(kind) is LoweredRecord:
                # The frame holds this record by value. Restrict repeated
                # matching to plain captures, without nested mutable tests.
                let direct = true
                for field in pattern.children:
                    if field.children.len() != 1 or field.children.get(0).kind not in ['ShorthandPattern', 'IdentifierPattern', 'WildcardPattern']:
                        direct := false
                if not direct:
                    result.append(statement)
                    continue
            else if (pattern.kind not in ['BooleanLiteral', 'IntegerLiteral', 'StringLiteral', 'CharLiteral', 'IdentifierPattern'] or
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
        if left.kind == 'Identifier' and left.value.starts_with('@match.first.') and guard.children.get(1).kind == 'PerformExpression':
            return guard.children.get(1)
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
            return self.match_action_request(arm.children.get(arm.children.len() - 1))
        return self.gated_operation(arm.children.get(1))

    # Capture the left operand of a comparison before evaluating its
    # effectful right operand. Only bypass a leading, literal false branch.
    # Only expose a right-hand operation when the left operand is a
    # literal truth value, including a comparison of direct integer answers.
    fn literal_truth(self, node: Node) -> string:
        if node.kind == 'BooleanLiteral':
            return node.value
        if node.kind != 'LogicalExpression' or node.children.len() != 2:
            return ''
        let left = node.children.get(0)
        let right = node.children.get(1)
        if (left.kind != 'IntegerLiteral' or right.kind != 'IntegerLiteral' or
            self.node_kind(left) not in ['int32', 'int64'] or self.node_kind(left) != self.node_kind(right) or
            left.value != '0' and not self.positive_loop_count(left.value) or
            right.value != '0' and not self.positive_loop_count(right.value)):
            return ''
        let a = int64(left.value)
        let b = int64(right.value)
        let op = node.token.value
        if op not in ['==', '!=', '<', '>', '<=', '>=']:
            return ''
        let holds = (op == '==' and a == b or op == '!=' and a != b or op == '<' and a < b or
                     op == '>' and a > b or op == '<=' and a <= b or op == '>=' and a >= b)
        return holds ? 'true' : 'false'

    fn stage_condition_operand(self, statement: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Node:
        let parts: list[Node] = [...statement.children]
        for index in 0..parts.len():
            let branch = parts.get(index)
            if branch.kind == 'ElseStatement':
                break
            let test = branch.children.get(0)
            if test.kind == 'BooleanLiteral' and test.value == 'false':
                continue
            let request_call = self.direct_request_call(test, operation)
            if request_call is Node and self.node_kind(request_call) == 'bool':
                let answer = self.stage_binding(request_call, 'bool', pending, placeholders)
                parts.set(index, Node(branch.kind, branch.value, branch.token, [answer, branch.children.get(1)]))
                return Node(statement.kind, statement.value, statement.token, parts)
            # Negation runs after the short circuit. Only its eager operand
            # belongs to the entry frame and the right side stays lazy.
            if test.kind == 'UnaryExpression' and test.token.value == 'not':
                let predicate = test.children.get(0)
                if predicate.kind != 'LogicalExpression' or predicate.token.value not in ['and', 'or']:
                    break
                let eager = predicate.children.get(0)
                if (eager.kind != 'PerformExpression' or self.count_effect_requests([statement], operation) != 1 or
                    self.effect_key(eager.children.get(eager.children.len() - 1)) != operation):
                    break
                let operand = self.stage_binding(eager, 'bool', pending, placeholders)
                let logic = Node(predicate.kind, predicate.value, predicate.token, [operand, predicate.children.get(1)])
                let negated = Node(test.kind, test.value, test.token, [logic])
                parts.set(index, Node(branch.kind, branch.value, branch.token, [negated, branch.children.get(1)]))
                return Node(statement.kind, statement.value, statement.token, parts)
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


    # A direct helper which only performs its operation has no intermediate
    # frame. Expose the request at the original guard or arm, never earlier.
    fn expose_arm_request(self, statement: Node, operation: string) -> Node:
        let arm = statement.children.get(1)
        for index in 1..arm.children.len():
            let call = arm.children.get(index)
            let request = self.direct_request_call(call, operation)
            if request is not Node:
                continue
            let parts: list[Node] = [...arm.children]
            parts.set(index, request)
            let changed: list[Node] = [...statement.children]
            changed.set(1, Node(arm.kind, arm.value, arm.token, parts))
            return Node(statement.kind, statement.value, statement.token, changed)
        return statement

    # The first arm has already been proved to match. Store its guard in a
    # local so the ordinary optional receiver path decides whether to ask
    # for an argument. A missing receiver never evaluates a default.
    fn stage_safe_guard(self, guard: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        if (guard.kind != 'LogicalExpression' or guard.token.value not in ['<', '<=', '>', '>=', '==', '!='] or
            guard.children.len() != 2 or guard.children.get(1).kind != 'IntegerLiteral'):
            return None
        let choice = guard.children.get(0)
        if choice.kind != 'CoalesceExpression' or choice.children.get(1).kind != 'IntegerLiteral':
            return None
        let safe = choice.children.get(0)
        if safe.kind != 'SafeMemberExpression' or safe.children.get(0).kind != 'Identifier':
            return None
        let receiver = safe.children.get(0)
        let call = safe.children.get(1)
        if call.kind != 'CallExpression' or call.children.len() > 1:
            return None
        let layout = self.layouts.object_layout(option_part(self.node_kind(receiver)))
        if layout is not LoweredClass or layout.bindings.len() != 0:
            return None
        let method = layout.method(call.value)
        if (method is not ClassMethod or method.is_static or method.signature.parameters.len() != 1 or
            method.signature.asynchronous or method.signature.generics.names.len() != 0 or user_effects(method.signature)):
            return None
        let inputs = call.children
        if inputs.len() == 0:
            let parameter = method.signature.parameters.get(0)
            if parameter.children.len() != 2:
                return None
            inputs := [parameter.children.get(1)]
        let request = inputs.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != operation):
            return None
        let applied = Node(call.kind, call.value, call.token, inputs)
        let member = Node(safe.kind, safe.value, safe.token, [receiver, applied])
        let selected = Node(choice.kind, choice.value, choice.token, [member, choice.children.get(1)])
        let test = Node(guard.kind, guard.value, guard.token, [selected, guard.children.get(1)])
        return self.stage_binding(test, 'bool', pending, placeholders)


    # A private cursor can act as a range binding when its only use is
    # as the match subject. In particular the suffix cannot read or write
    # an older binding, and the match must not mutate the cursor.
    fn counted_match(self, commands: list[Node]) -> list[Node]:
        if commands.len() != 3:
            return commands
        let counter = commands.get(0)
        let iteration = commands.get(1)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            iteration.kind != 'LoopStatement' or iteration.children.len() != 2 or
            self.references_loop_index([commands.get(2)], counter.value)):
            return commands
        let expanded = self.counter_range(counter, iteration)
        if expanded is not Node:
            return commands
        let body = expanded.children.get(2).children
        if body.len() not in [1, 3] or body.get(0).kind != 'MatchStatement':
            return commands
        if body.len() == 3 and not self.independent_match_tail(body, counter.value):
            return commands
        let parts = body.get(0).children
        if parts.get(0).kind != 'Identifier' or parts.get(0).value != counter.value:
            return commands
        for index in 1..parts.len():
            if self.references_loop_index([parts.get(index)], counter.value):
                return commands
        return [expanded, commands.get(2)]

    # Only flatten a following request when it cannot refer to the range
    # binder. A local consumed immediately gets a fresh slot per iteration.
    fn independent_match_tail(self, body: list[Node], name: string) -> bool:
        if body.len() == 1:
            return true
        if body.get(1).kind == 'DestructuringDeclaration':
            return self.supports_tuple_tail(body, name)
        if not self.quiet_print_match(body.get(0)):
            return false
        let suffix = body.get(1)
        if body.len() == 2:
            return (suffix.kind == 'PerformExpression' and suffix.children.len() == 1 and
                    self.suspension_type(self.node_kind(suffix)))
        if (body.len() != 3 or suffix.kind != 'VariableDeclaration' or suffix.children.len() == 0 or
            self.references_loop_index([suffix, body.get(2)], name) or not self.suspension_type(self.node_kind(suffix))):
            return false
        let action = body.get(2)
        let input = suffix.children.get(suffix.children.len() - 1)
        return (input.kind in ['PerformExpression', 'CoalesceExpression'] and action.kind == 'CallExpression' and
                action.value == 'print' and action.children.len() == 1 and action.children.get(0).kind == 'Identifier' and
                action.children.get(0).value == suffix.value and self.node_kind(input) == self.node_kind(suffix))

    # A bounded literal range of independent matches needs only one stage
    # per item. Give every subject a stable value, including when the index
    # shadows a local outside the loop. Never duplicate a label or a jump.
    fn expand_guard_iterations(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        let output: list[Node] = []
        for position in 0..commands.len():
            let step = commands.get(position)
            if step.kind == 'LoopStatement' and position > 0 and self.stage_counter_echo(commands, position, operation, output, placeholders):
                continue
            if step.kind == 'ForStatement' and self.stage_sparse_range(step, operation, output, placeholders):
                continue
            if step.kind != 'ForStatement' or step.children.len() != 3:
                output.append(step)
                continue
            let source = step.children.get(1)
            let body = step.children.get(2).children
            let names = step.children.get(0).children
            if (source.kind != 'RangeExpression' or source.value != '..' or source.children.len() != 2 or
                names.len() != 1 or names.get(0).kind != 'IdentifierPattern' or body.len() == 0 or
                body.get(0).kind != 'MatchStatement' or self.count_effect_requests(body, operation) != 1):
                output.append(step)
                continue
            let lower = source.children.get(0)
            let upper = source.children.get(1)
            let statement = body.get(0)
            let subject = statement.children.get(0)
            if (lower.kind != 'IntegerLiteral' or upper.kind != 'IntegerLiteral' or
                lower.value != '0' and not self.positive_loop_count(lower.value) or not self.positive_loop_count(upper.value) or
                int64(lower.value) >= int64(upper.value) or int64(upper.value) - int64(lower.value) > 8 or
                not self.independent_match_tail(body, names.get(0).value) or
                subject.kind != 'Identifier' or subject.value == names.get(0).value and self.node_kind(subject) not in ['int32', 'int64']):
                output.append(step)
                continue
            let direct = true
            for index in 1..statement.children.len():
                let arm = statement.children.get(index)
                let action = arm.children.get(arm.children.len() - 1)
                if (action.kind != 'CallExpression' or not self.suspension_input_call(action) or
                    self.references_loop_index(arm.children, names.get(0).value)):
                    direct := false
            if not direct:
                output.append(step)
                continue
            for index in int64(lower.value)..int64(upper.value):
                if subject.value != names.get(0).value:
                    output.append(statement)
                else:
                    let value = Node('IntegerLiteral', `{index}`, subject.token, [])
                    let id = key(value.kind, value.token, value.value)
                    placeholders.append(id)
                    self.kinds.set(id, Annotation { kind: value.kind, token: value.token, value: value.value, inferred: self.node_kind(subject) })
                    let parts: list[Node] = [...statement.children]
                    parts.set(0, value)
                    output.append(Node(statement.kind, statement.value, statement.token, parts))
                if body.len() > 1 and body.get(1).kind == 'DestructuringDeclaration':
                    let iteration_value = output.get(output.len() - 1).children.get(0)
                    self.stage_tuple_tail(body, names.get(0).value, iteration_value, output, placeholders)
                else if body.len() == 2:
                    let request = body.get(1)
                    let _ = self.stage_binding(request, self.node_kind(request), output, placeholders)
                else if body.len() == 3:
                    let suffix = body.get(1)
                    let action = body.get(2)
                    let input = suffix.children.get(suffix.children.len() - 1)
                    let answer = self.stage_binding(input, self.node_kind(suffix), output, placeholders)
                    output.append(Node(action.kind, action.value, action.token, [answer]))
        return output


    fn direct_request_call(self, call: Node, operation: string) -> Option[Node]:
        if call.kind != 'CallExpression' or call.children.len() != 0:
            return None
        let info = self.kinds.get(key(call.kind, call.token, call.value))
        if info is not Annotation or info.reference_module != self.scope or info.reference_name != call.value:
            return None
        let helper = self.signatures.get(qualified(self.scope, call.value))
        if (helper is not Signature or helper.asynchronous or helper.body.len() != 1 or
            helper.generics.names.len() != 0 or helper.parameters.len() != 0 or helper.measure_group != ''):
            return None
        let returned = helper.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let request = returned.children.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != operation or self.node_kind(request) != helper.return_type):
            return None
        return request

    # Only the first statement can depend on the unchanged literal argument.
    fn select_guard_branch(self, commands: list[Node], routine: Signature, invocation: Node) -> list[Node]:
        if commands.len() == 0 or commands.get(0).kind != 'ConditionalStatement' or routine.parameters.len() != invocation.children.len():
            return commands
        let arm = commands.get(0).children.get(0)
        let flag = arm.children.get(0)
        let body = arm.children.get(1).children
        if commands.len() == 1 and flag.kind == 'BooleanLiteral':
            if flag.value == 'false':
                let branches = commands.get(0).children
                if branches.len() != 2 or branches.get(1).kind != 'ElseStatement':
                    return commands
                body := branches.get(1).children
            if body.len() > 0 and body.get(body.len() - 1).kind == 'ReturnStatement':
                return body
        let position = routine.parameter_index(flag.value)
        if flag.kind != 'Identifier' or position < 0 or body.len() != 1 or body.get(0).kind != 'MatchStatement':
            return commands
        let value = invocation.children.get(position)
        if value.kind != 'BooleanLiteral' or value.value != 'true':
            return commands
        let selected: list[Node] = [...commands]
        selected.set(0, body.get(0))
        return selected

    # A literal tuple of independent pure values may be stored directly
    # into named slots. A discarded field may not hide observable work.
    fn save_tuple_fields(self, statement: Node, pending: list[Node], placeholders: list[string]) -> bool:
        if statement.children.len() != 2:
            return false
        let source = statement.children.get(0)
        let pattern = statement.children.get(1)
        if (source.kind != 'TupleLiteral' or pattern.kind != 'TuplePattern' or source.children.len() != pattern.children.len() or
            not fixed_tuple_kind(self.node_kind(source))):
            return false
        let values: list[Node] = []
        let names: set[string] = {}
        for index in 0..pattern.children.len():
            let field = pattern.children.get(index)
            let value = source.children.get(index)
            if (field.kind not in ['IdentifierPattern', 'WildcardPattern'] or
                value.kind not in ['Identifier', 'IntegerLiteral', 'StringLiteral', 'BooleanLiteral'] or
                value.kind == 'Identifier' and names.contains(value.value) or not self.suspension_type(self.node_kind(value))):
                return false
            if field.kind == 'WildcardPattern':
                continue
            let name = field.value
            let id = key('VariableDeclaration', field.token, name)
            if self.kinds.get(id) is not None or not names.add(name):
                return false
            values.append(Node('VariableDeclaration', name, field.token, [value]))
        for slot in values:
            let id = key(slot.kind, slot.token, slot.value)
            placeholders.append(id)
            self.kinds.set(id, Annotation { kind: slot.kind, token: slot.token, value: slot.value, inferred: self.node_kind(slot.children.get(0)) })
            pending.append(slot)
        return true


    fn quiet_print_match(self, statement: Node) -> bool:
        if (statement.value != '' or statement.children.len() < 2 or
            not self.suspension_prefix_expression(statement.children.get(0))):
            return false
        for index in 1..statement.children.len():
            let arm = statement.children.get(index)
            let action = arm.children.get(arm.children.len() - 1)
            if (action.kind != 'CallExpression' or not self.suspension_input_call(action) or
                arm.children.len() == 3 and not self.pure_guard_operand(arm.children.get(1))):
                return false
        return true

    fn gated_answer(self, first: Node, result: list[Node], placeholders: list[string]) -> Node:
        let name = `@match.first.{placeholders.len()}`
        for tag in ['VariableDeclaration', 'Identifier']:
            let id = key(tag, first.token, name)
            placeholders.append(id)
            self.kinds.set(id, Annotation { kind: tag, token: first.token, value: name, inferred: self.node_kind(first) })
        result.append(Node('VariableDeclaration', name, first.token, [first]))
        return Node('Identifier', name, first.token, [])

    fn materialized_guard(self, node: Node) -> bool:
        return (node.kind == 'VariableDeclaration' and node.value.starts_with('@match.first.') or
                node.kind == 'ReturnStatement' and node.value == '@match.result')

    fn materialized_request(self, node: Node) -> Option[Node]:
        if node.kind == 'VariableDeclaration':
            return node.children.get(0)
        let first = node.children.get(0).children.get(1)
        return self.match_action_request(first.children.get(1))

    # Only the first unconditional operand may precede a suspension.
    # Pattern-bound strings are immutable, and len uses no user callback.
    fn match_action_request(self, action: Node) -> Option[Node]:
        let node = action
        loop node.kind != 'PerformExpression':
            if node.kind in ['CallExpression', 'CastExpression'] and node.children.len() > 0:
                node := node.children.get(0)
                continue
            if node.kind != 'BinaryExpression' or node.children.len() != 2:
                return None
            let left = node.children.get(0)
            if self.match_length_operand(left):
                node := node.children.get(1)
                continue
            if left.kind == 'CastExpression' and left.token.value == 'int32' and left.children.len() == 1:
                let length = left.children.get(0)
                if length.kind == 'CallExpression' and self.pure_guard_operand(length):
                    node := node.children.get(1)
                    continue
            node := left
        return node.children.len() == 1 ? node : None

    # Preserve the original expression in the callback, including the
    # implicit conversions of the selected arm. An unmatched list takes
    # the ordinary fallback without observing a dummy managed answer.
    fn returned_match_gate(self, statement: Node, operation: string, result: list[Node], placeholders: list[string]) -> bool:
        if statement.children.len() != 1:
            return false
        let expression = statement.children.get(0)
        if expression.kind != 'MatchExpression' or expression.children.len() < 3:
            return false
        let subject = expression.children.get(0)
        let arm = expression.children.get(1)
        if (arm.children.len() != 2 or arm.children.get(0).kind != 'ListPattern' or
            self.node_kind(subject) != 'list[string]' or not self.suspension_prefix_expression(subject)):
            return false
        let request = self.match_action_request(arm.children.get(1))
        if (request is not Node or self.effect_key(request.children.get(0)) != operation or
            self.count_effect_requests([expression], operation) != 1):
            return false
        let snapshot = Node('EffectListSnapshot', '', subject.token, [subject])
        let held = self.stage_binding(snapshot, 'list[string]', result, placeholders)
        let yes = Node('BooleanLiteral', 'true', arm.token, [])
        let no = Node('BooleanLiteral', 'false', arm.token, [])
        let wildcard = Node('WildcardPattern', '_', arm.token, [])
        let check = Node('MatchExpression', '@match.gate', expression.token, [
            held, Node('MatchArm', '', arm.token, [arm.children.get(0), yes]), Node('MatchArm', '', arm.token, [wildcard, no])])
        let site = key(check.kind, check.token, check.value)
        placeholders.append(site)
        self.kinds.set(site, Annotation { kind: check.kind, token: check.token, value: check.value, inferred: 'bool' })
        let _ = self.stage_binding(check, 'bool', result, placeholders)
        let parts: list[Node] = [...expression.children]
        parts.set(0, held)
        let value = Node(expression.kind, expression.value, expression.token, parts)
        result.append(Node(statement.kind, '@match.result', statement.token, [value]))
        return true

    # The match runs once per answer against the original list snapshot.
    # A failed pattern skips both calls. For short-circuit operators the
    # first answer also controls entry into the second continuation.
    fn paired_guard(self, statement: Node, operation: string, result: list[Node], placeholders: list[string]) -> bool:
        let subject = statement.children.get(0)
        let arm = statement.children.get(1)
        let pattern = arm.children.get(0)
        let guard = arm.children.get(1)
        if (pattern.kind != 'ListPattern' or self.node_kind(subject) != 'list[string]' or
            not self.suspension_prefix_expression(subject) or guard.kind != 'LogicalExpression' or
            guard.children.len() != 2 or self.count_effect_requests([statement], operation) != 2):
            return false
        let first = guard.children.get(0)
        let second = guard.children.get(1)
        let action = false
        if second.kind == 'IntegerLiteral' and guard.token.value in ['>', '<', '==', '!=', '>=', '<=']:
            let nested = self.match_action_request(arm.children.get(2))
            if nested is not Node:
                return false
            second := nested
            action := true
        for request in [first, second]:
            if (request.kind != 'PerformExpression' or request.children.len() != 1 or
                self.effect_key(request.children.get(0)) != operation):
                return false
        let snapshot = Node('EffectListSnapshot', '', subject.token, [subject])
        let held = self.stage_binding(snapshot, self.node_kind(subject), result, placeholders)
        let yes = Node('BooleanLiteral', 'true', statement.token, [])
        let no = Node('BooleanLiteral', 'false', statement.token, [])
        let wildcard = Node('WildcardPattern', '_', statement.token, [])
        let fallback = Node('MatchArm', '', arm.token, [wildcard, no])
        let check = Node('MatchExpression', '@match.gate', statement.token, [
            held, Node('MatchArm', '', arm.token, [pattern, yes]), fallback])
        let site = key(check.kind, check.token, check.value)
        placeholders.append(site)
        self.kinds.set(site, Annotation { kind: check.kind, token: check.token, value: check.value, inferred: 'bool' })
        let gate = self.stage_binding(check, 'bool', result, placeholders)
        let answer = self.gated_answer(first, result, placeholders)
        let next = gate
        if guard.token.value in ['and', 'or']:
            let test_node = answer
            if guard.token.value == 'or':
                test_node := Node('TernaryExpression', '@match.or', guard.token, [answer, no, yes])
                let id = key(test_node.kind, test_node.token, test_node.value)
                placeholders.append(id)
                self.kinds.set(id, Annotation { kind: test_node.kind, token: test_node.token, value: test_node.value, inferred: 'bool' })
            next := Node(check.kind, check.value, check.token, [held, Node('MatchArm', '', arm.token, [pattern, test_node]), fallback])
        let comparison = Node(guard.kind, guard.value, guard.token, [answer, guard.children.get(1)])
        if action:
            next := Node(check.kind, check.value, check.token, [held, Node('MatchArm', '', arm.token, [pattern, comparison]), fallback])
        let _ = self.stage_binding(next, 'bool', result, placeholders)
        let parts: list[Node] = [...statement.children]
        parts.set(0, held)
        parts.set(1, Node(arm.kind, arm.value, arm.token, [pattern, comparison, arm.children.get(2)]))
        result.append(Node(statement.kind, action ? '@match.action' : '@match.gated', statement.token, parts))
        return true

    # An irrefutable item binding is available before the guard. Keep it
    # in the collection frame until every branch leaves this iteration.
    fn match_item_fold(self, commands: list[Node], operation: string, placeholders: list[string]) -> list[Node]:
        if commands.len() != 2 or commands.get(0).kind != 'ForStatement' or commands.get(1).kind != 'ReturnStatement':
            return []
        let iteration = commands.get(0)
        let returned = commands.get(1)
        let source = iteration.children.get(1)
        let bindings = iteration.children.get(0).children
        let body = iteration.children.get(2)
        if (source.kind != 'Identifier' or self.node_kind(source) != 'list[string]' or bindings.len() != 1 or
            bindings.get(0).kind != 'IdentifierPattern' or body.children.len() != 1 or returned.children.len() != 1 or
            returned.children.get(0).kind != 'IntegerLiteral'):
            return []
        let statement = body.children.get(0)
        if (statement.kind != 'MatchStatement' or statement.children.len() != 3 or statement.children.get(0).kind != 'Identifier' or
            statement.children.get(0).value != bindings.get(0).value or self.count_effect_requests([statement], operation) != 1):
            return []
        let arm = statement.children.get(1)
        if arm.children.len() != 3 or arm.children.get(0).kind != 'IdentifierPattern':
            return []
        let guard = arm.children.get(1)
        if guard.kind != 'PerformExpression' or guard.children.len() != 1 or self.effect_key(guard.children.get(0)) != operation:
            return []
        let steps: list[Node] = []
        let answer = self.stage_binding(guard, 'bool', steps, placeholders)
        let changed = Node(arm.kind, arm.value, arm.token, [arm.children.get(0), answer, arm.children.get(2)])
        steps.append(Node(statement.kind, statement.value, statement.token, [statement.children.get(0), changed, statement.children.get(2)]))
        let block = Node(body.kind, body.value, body.token, steps)
        let seed = Node('EffectLoopResult', '@match.item', returned.token, returned.children)
        return [seed, Node(iteration.kind, iteration.value, iteration.token, [iteration.children.get(0), source, block]), returned]

    # An optional call with a non-optional result evaluates exactly one
    # of its argument and its fallback. A literal subject proves the first
    # pattern matches before selecting either operation. The original
    # option remains available to every resumed copy of the guard.
    fn optional_request_pair(self, routine: Signature, subject: Node,
                             handlers: map[string, Node]) -> Option[EffectSuspension]:
        let body = self.terminal_handler_body(routine.body, routine, subject)
        if body.len() == 0 or body.get(0).kind != 'MatchStatement' or body.get(0).children.len() < 2:
            return None
        let statement = body.get(0)
        let value = statement.children.get(0)
        let arm = statement.children.get(1)
        if (arm.children.len() != 3 or value.kind not in ['IntegerLiteral', 'BooleanLiteral'] or
            arm.children.get(0).kind != value.kind or arm.children.get(0).value != value.value):
            return None
        let test = arm.children.get(1)
        if test.kind != 'LogicalExpression' or test.children.len() != 2 or test.children.get(1).kind != 'IntegerLiteral':
            return None
        let choice = test.children.get(0)
        if choice.kind != 'CoalesceExpression':
            return None
        let safe = choice.children.get(0)
        let fallback = choice.children.get(1)
        if (safe.kind != 'SafeMemberExpression' or safe.children.get(0).kind != 'Identifier' or
            fallback.kind != 'PerformExpression' or fallback.children.len() != 1):
            return None
        let receiver = safe.children.get(0)
        let call = safe.children.get(1)
        let position = routine.parameter_index(receiver.value)
        if position < 0 or call.kind != 'CallExpression' or call.children.len() != 1:
            return None
        let layout = self.layouts.object_layout(option_part(routine.parameter_types.get(position)))
        if layout is not LoweredClass or layout.bindings.len() != 0:
            return None
        let method = layout.method(call.value)
        let argument = call.children.get(0)
        if (method is not ClassMethod or method.is_static or method.signature.parameters.len() != 1 or
            method.signature.asynchronous or method.signature.generics.names.len() != 0 or user_effects(method.signature) or
            argument.kind != 'PerformExpression' or argument.children.len() != 1 or
            self.node_kind(argument) != self.node_kind(fallback) or method.signature.return_type != self.node_kind(argument) or
            not self.suspension_value(self.node_kind(argument))):
            return None
        let first = self.effect_key(argument.children.get(0))
        let second = self.effect_key(fallback.children.get(0))
        let primary = handlers.get(first)
        let alternate = handlers.get(second)
        if (primary is not Node or alternate is not Node or first == second or
            self.count_effect_requests(body, first) != 1 or self.count_effect_requests(body, second) != 1):
            return None
        let contract = match self.effect_operation(argument.children.get(0)):
            Ok(signature) => signature
            Err(_) => None
        if contract is not Signature:
            return None
        # Both arms consume the same answer slot; only the selected arm
        # evaluates the replacement. Carry the original operation token.
        let rewritten = Node(choice.kind, choice.value, choice.token, [safe, argument])
        let comparison = Node(test.kind, test.value, test.token, [rewritten, test.children.get(1)])
        let parts: list[Node] = [...statement.children]
        parts.set(1, Node(arm.kind, arm.value, arm.token, [arm.children.get(0), comparison, arm.children.get(2)]))
        let tail: list[Node] = [...body]
        tail.set(0, Node(statement.kind, statement.value, statement.token, parts))
        let request = Node('EffectOptionalPair', receiver.value, argument.token, argument.children)
        let suspension = EffectSuspension(routine, contract, request, [], [], [], 0, tail, routine.parameter_types.clone(), None)
        suspension.stage_clauses := [primary, alternate]
        return suspension
