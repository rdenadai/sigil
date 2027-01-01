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
        if node.kind in ['SpreadExpression', 'ReceiverMember'] and node.children.len() != 0:
            return self.first_effect_suspension(node.children.get(0), saved)
        if node.kind in ['CallExpression', 'ListLiteral', 'RecordLiteral']:
            for part in node.children:
                if part.kind == 'SpreadExpression' and part.children.len() == 1:
                    let value = part.children.get(0)
                    if value.kind == 'PerformExpression':
                        return value
                    if value.kind == 'Identifier' and saved.contains(value.value) and fixed_tuple_kind(self.node_kind(value)):
                        continue
                if part.kind == 'PerformExpression' and node.children.get(0).kind == 'SpreadExpression':
                    return part
                if part.kind not in ['IntegerLiteral', 'FloatLiteral', 'StringLiteral', 'BooleanLiteral']:
                    break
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

    # A literal text segment proves that the bound string is nonempty.
    # Save the subject before the optional call and keep the original
    # match, including the scope of a shadowing identifier, on resume.
    fn nonempty_match_guard(self, statement: Node, operation: string, result: list[Node], placeholders: list[string]) -> bool:
        let subject = statement.children.get(0)
        let arm = statement.children.get(1)
        let pattern = arm.children.get(0)
        let guard = arm.children.get(1)
        if (subject.kind != 'StringTemplate' or not self.stage_literal(subject, {}) or pattern.kind != 'IdentifierPattern' or
            guard.kind != 'LogicalExpression' or guard.token.value != 'and' or self.count_effect_requests([statement], operation) != 1):
            return false
        let left = guard.children.get(0)
        if (left.kind != 'LogicalExpression' or left.token.value != '>' or left.children.get(1).kind != 'IntegerLiteral' or
            left.children.get(1).value != '0' or not self.pure_guard_operand(left.children.get(0))):
            return false
        let length = left.children.get(0)
        if length.kind != 'CallExpression' or length.children.get(0).value != pattern.value:
            return false
        for part in subject.children:
            if part.kind != 'TemplateText' or part.value == '':
                continue
            let pending: list[Node] = []
            let value = self.stage_binding(subject, 'string', pending, placeholders)
            let staged = self.stage_safe_guard(guard.children.get(1), operation, pending, placeholders)
            if staged is not Node:
                return false
            for step in pending:
                result.append(step)
            let parts: list[Node] = [...statement.children]
            parts.set(0, value)
            parts.set(1, Node(arm.kind, arm.value, arm.token, [pattern, staged, arm.children.get(2)]))
            result.append(Node(statement.kind, statement.value, statement.token, parts))
            return true
        return false

    # A receiver supplied by an unconditional short constructor answer
    # cannot take the None branch. Keep its construction ahead of the
    # argument, then run the method prefix separately on each resumption.
    fn definite_method_operand(self, handler: Node, placeholders: list[string]) -> Option[Node]:
        let call = handler.children.get(0)
        if (call.kind != 'CallExpression' or call.children.len() != 0 or self.local_or_global(call.value) is StorageSlot or
            self.substitutions.len() != 0):
            return None
        let routine = self.suspension_routine(call, self.node_kind(call))
        if (routine is not Signature or routine.asynchronous or routine.measure_group != '' or routine.body.len() != 1 or
            routine.parameters.len() != 0 or not signed(routine.return_type)):
            return None
        let returned = routine.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let choice = returned.children.get(0)
        if choice.kind != 'CoalesceExpression' or choice.children.get(0).kind != 'SafeMemberExpression':
            return None
        let safe = choice.children.get(0)
        let receiver = safe.children.get(0)
        let invoke = safe.children.get(1)
        if (receiver.kind != 'PerformExpression' or receiver.children.len() != 1 or invoke.kind != 'CallExpression' or
            invoke.children.len() != 1 or invoke.children.get(0).kind != 'PerformExpression'):
            return None
        let concrete = option_part(self.node_kind(receiver))
        let layout = self.layouts.object_layout(concrete)
        if layout is not LoweredClass or layout.bindings.len() != 0:
            return None
        let instance: Option[Node] = None
        for index in 1..handler.children.len():
            let clause = handler.children.get(index)
            if self.effect_key(clause.children.get(clause.children.len() - 2)) != self.effect_key(receiver.children.get(0)):
                continue
            let step = clause.children.get(0)
            if clause.children.len() == 3 and step.kind == 'ResumeExpression' and step.children.len() == 1:
                let value = step.children.get(0)
                if (value.kind == 'CallExpression' and value.children.len() == 0 and self.node_kind(value) == concrete and
                    self.suspension_constructor_input(value)):
                    let info = self.kinds.get(key(value.kind, value.token, value.value))
                    if info is Annotation and info.reference_module == '@new':
                        instance := value
        if instance is not Node:
            return None
        let method = layout.method(invoke.value)
        let owner = layout.methods.get(invoke.value)
        if (method is not ClassMethod or method.is_static or owner is not ClassLayout or owner.module_name != self.scope):
            return None
        let target = method.signature
        if (target.asynchronous or target.generics.names.len() != 0 or target.measure_group != '' or
            target.parameters.len() != 1 or target.return_type != routine.return_type or
            target.parameter_types.get(0) != self.node_kind(invoke.children.get(0)) or target.body.len() not in [1, 2]):
            return None
        let tail = target.body.get(target.body.len() - 1)
        if tail.kind != 'ReturnStatement' or tail.children.len() != 1:
            return None
        let value = tail.children.get(0)
        let name = target.parameters.get(0).value
        if (value.kind != 'BinaryExpression' or value.children.get(0).kind != 'Identifier' or value.children.get(0).value != name or
            value.children.get(1).kind != 'PerformExpression' or value.children.get(1).children.len() != 1):
            return None
        let steps: list[Node] = []
        let _ = self.stage_binding(instance, concrete, steps, placeholders)
        let arg = self.stage_binding(invoke.children.get(0), target.parameter_types.get(0), steps, placeholders)
        if target.body.len() == 2:
            let step = target.body.get(0)
            if (step.kind != 'CallExpression' or step.value != 'print' or step.children.len() != 1 or
                step.children.get(0).kind != 'Identifier' or step.children.get(0).value != name):
                return None
            steps.append(Node('EffectCleanup', '', step.token, [self.replace_lambda_parameter(step, name, arg)]))
        let result = self.replace_lambda_parameter(value, name, arg)
        for offset in 0..steps.len():
            let step = steps.get(steps.len() - offset - 1)
            let key_name = `@safe.{call.token.line}.{call.token.column}.{offset}`
            result := self.staged_member(Node('EffectOperandScope', key_name, call.token, [step, result]), routine.return_type, placeholders)
        return result
