    # Assignment targets in CPS have two times of evaluation. Save a
    # compound operation's old operand before the request; perform the
    # store only in the resumed suffix. This is also the rule for writes
    # used as subexpressions, including the arguments of another call.
    fn normalize_effect_writes(self, routine: Signature, statements: list[Node], operation: string,
                               placeholders: list[string]) -> list[Node]:
        let commands: list[Node] = []
        for statement in self.unroll_template_writes(statements, operation):
            let candidate = statement
            if statement.kind == 'AssignmentExpression' and statement.children.len() == 2:
                let source = self.project_write_calls(statement.children.get(1), operation, placeholders)
                candidate := Node(statement.kind, statement.value, statement.token, [statement.children.get(0), source])
            if not self.contains_suspended_write(candidate, operation):
                commands.append(statement)
                continue
            let staged: list[Node] = []
            let replacement = self.stage_write_operand(routine, candidate, operation, staged, placeholders)
            if replacement is not Node:
                commands.append(statement)
                continue
            for binding in staged:
                commands.append(binding)
            if statement.kind != 'AssignmentExpression':
                commands.append(replacement)
        return commands

    fn contains_suspended_write(self, node: Node, operation: string) -> bool:
        if node.kind == 'AssignmentExpression':
            return self.count_effect_requests([node], operation) != 0
        if node.kind in ['HandleExpression', 'LambdaExpression', 'FunctionDeclaration']:
            return false
        for child in node.children:
            if self.contains_suspended_write(child, operation):
                return true
        return false

    fn stage_write_operand(self, routine: Signature, node: Node, operation: string, staged: list[Node],
                           placeholders: list[string]) -> Option[Node]:
        if node.kind == 'EffectWriteCall':
            let first = node.children.get(0)
            if first.kind == 'PerformExpression':
                let ignored = self.stage_write_operand(routine, first, operation, staged, placeholders)
                if ignored is not Node:
                    return None
                return node.children.get(1)
            let step = Node('EffectWriteInput', '', first.token, [first])
            let _ = self.stage_binding(step, self.node_kind(first), staged, placeholders)
            return self.stage_write_operand(routine, node.children.get(1), operation, staged, placeholders)
        if node.kind == 'PerformExpression':
            let kind = self.node_kind(node)
            if not self.suspension_type(kind) or self.effect_key(node.children.get(node.children.len() - 1)) != operation:
                return None
            return self.stage_binding(node, kind, staged, placeholders)
        if node.kind == 'AssignmentExpression':
            let target = self.stage_write_target(routine, node.children.get(0), staged, placeholders)
            if target is not Node:
                return None
            let kind = self.node_kind(node)
            if not self.suspension_type(kind):
                return None
            let saved: list[Node] = []
            if node.token.kind not in [':=', '=']:
                if not self.suspension_value(kind):
                    return None
                let read = Node('EffectWriteInput', '', target.token, [target])
                saved.append(self.stage_binding(read, kind, staged, placeholders))
            let answer = self.stage_write_operand(routine, node.children.get(1), operation, staged, placeholders)
            if answer is not Node:
                return None
            let write = Node(node.kind, node.value, node.token, [target, answer, ...saved])
            let assigned = Node('EffectWriteInput', '', write.token, [write])
            return self.stage_binding(assigned, kind, staged, placeholders)
        # A persistent update reads the pre-suspension version and returns
        # a new collection. A local receiver already travels in the frame,
        # so stage its arguments without re-evaluating a global or a field.
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            let method = node.children.get(0)
            let kind = self.node_kind(node)
            if (method.kind != 'CallExpression' or method.value not in ['append', 'set', 'add', 'remove'] or
                not self.unit.analysis.records.persistent_collection(kind)):
                return None
            let receiver = false
            for declaration in routine.body:
                if (declaration.kind == 'VariableDeclaration' and declaration.value == node.value and
                    self.node_kind(declaration) == kind):
                    receiver := true
                    break
            if not receiver:
                return None
            let member = self.stage_write_operand(routine, method, operation, staged, placeholders)
            if member is not Node:
                return None
            return Node(node.kind, node.value, node.token, [member])
        if node.kind not in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration', 'DestructuringDeclaration',
                             'BinaryExpression', 'Parenthesized', 'StringTemplate', 'TupleLiteral', 'ListLiteral', 'CallExpression']:
            return None
        let parts: list[Node] = [...node.children]
        let pending = self.count_effect_requests([node], operation)
        for index in 0..parts.len():
            if pending == 0:
                break
            let child = parts.get(index)
            let count = self.count_effect_requests([child], operation)
            if count == 0:
                if (child.kind in ['Identifier', 'ClassMemberAccess'] and self.direct_effect_target(child) and
                    self.suspension_type(self.node_kind(child))):
                    let read = Node('EffectWriteInput', '', child.token, [child])
                    parts.set(index, self.stage_binding(read, self.node_kind(child), staged, placeholders))
                    continue
                if child.kind not in ['TemplateText', 'TypeAnnotation', 'IntegerLiteral', 'BooleanLiteral', 'StringLiteral']:
                    return None
                continue
            let part = self.stage_write_operand(routine, child, operation, staged, placeholders)
            if part is not Node:
                return None
            parts.set(index, part)
            pending -= count
        return Node(node.kind, node.value, node.token, parts)

    fn direct_effect_target(self, node: Node) -> bool:
        if node.kind == 'Identifier':
            return true
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1:
            return false
        let member = node.children.get(0)
        return member.kind == 'ClassMemberAccess' and member.children.len() == 0

    # In a chained write the receiver may itself be an assignment. Its
    # identity must survive even when the operation aborts or an outer
    # handler replaces the corresponding field before the next resume.
    fn stage_write_target(self, routine: Signature, target: Node, staged: list[Node],
                          placeholders: list[string]) -> Option[Node]:
        if self.direct_effect_target(target):
            return target
        let owner: Option[Node] = None
        let member: Option[Node] = None
        let kind = ''
        if target.kind == 'ReceiverMember' and target.children.len() == 2:
            let receiver = target.children.get(0)
            let expression = receiver
            loop expression.kind == 'Parenthesized':
                expression := expression.children.get(0)
            if (expression.kind != 'AssignmentExpression' or expression.token.kind != ':=' or
                not self.direct_effect_target(expression.children.get(0)) or not self.suspension_input_call(expression.children.get(1))):
                return None
            owner := receiver
            kind := self.node_kind(receiver)
            member := target.children.get(1)
        else if target.kind == 'ClassMemberAccess' and target.children.len() == 1:
            let part = target.children.get(0)
            let index = routine.parameter_index(target.value)
            if index < 0 or part.kind != 'ClassMemberAccess' or part.children.len() != 1:
                return None
            let layout = self.layouts.object_layout(routine.parameter_types.get(index))
            if layout is not LoweredClass:
                return None
            let field = layout.field_index(part.value)
            if field < 0:
                return None
            kind := layout.fields.get(field).kind
            owner := Node(target.kind, target.value, target.token, [Node(part.kind, part.value, part.token, [])])
            member := part.children.get(0)
        if (owner is not Node or member is not Node or member.kind != 'ClassMemberAccess' or
            member.children.len() != 0 or self.layouts.object_layout(kind) is not LoweredClass):
            return None
        let held = self.stage_binding(Node('EffectWriteInput', '', owner.token, [owner]), kind, staged, placeholders)
        return Node('ReceiverMember', '', target.token, [held, member])

    # A spread is evaluated before the following field. A record is
    # already a value, but a list needs its own sequence of elements so
    # edits by the handler cannot change what has already been copied.
    fn suspended_spread(self, value: Node, operation: string, pending: list[Node], placeholders: list[string]) -> Option[Node]:
        let spread = value.children.get(0)
        let base = spread.children.get(0)
        let kind = self.node_kind(base)
        if not self.suspension_type(kind) or not self.suspension_prefix_expression(base):
            return None
        let input = base
        if value.kind == 'ListLiteral':
            if not kind.starts_with('list['):
                return None
            input := Node('EffectListSnapshot', '', base.token, [base])
        else if kind != self.node_kind(value):
            return None
        let saved = self.stage_binding(input, kind, pending, placeholders)
        let parts = [Node(spread.kind, spread.value, spread.token, [saved])]
        for index in 1..value.children.len():
            let field = value.children.get(index)
            let named = value.kind == 'RecordLiteral'
            if named and (field.kind != 'NamedArgument' or field.children.len() != 1):
                return None
            let request = named ? field.children.get(0) : field
            if request.kind != 'PerformExpression' or self.count_effect_requests([request], operation) != 1:
                return None
            let result = self.stage_binding(request, self.node_kind(request), pending, placeholders)
            parts.append(named ? Node(field.kind, field.value, field.token, [result]) : result)
        return Node(value.kind, value.value, value.token, parts)

    # A comparison chain evaluates its first two operands once, then
    # requests the third operand only when the first comparison passed.
    # Reuse both saved values inside the ordinary comparison emitter so
    # later operators keep their short-circuit behaviour in each copy.
    fn suspend_comparison_chain(self, node: Node, clause: Node, kind: string,
                                placeholders: list[string]) -> Result[Operand, CodegenError]:
        let expression = node.children.get(0)
        let operators = expression.children.get(0)
        let operands = expression.children.get(1)
        if kind != 'bool' or operands.children.len() < 3:
            return Err(unsupported(expression))
        let request = operands.children.get(2)
        let reference = clause.children.get(clause.children.len() - 2)
        let operation = self.effect_key(reference)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != operation or self.count_effect_requests([expression], operation) != 1):
            return Err(unsupported(expression))
        let prelude: list[Node] = []
        let kinds: list[string] = []
        let values: list[Node] = []
        for index in 0..2:
            let source = operands.children.get(index)
            let stored = self.node_kind(source)
            if (source.kind != 'IntegerLiteral' and (source.kind != 'CallExpression' or source.children.len() != 0 or
                not self.suspension_input_call(source)) or not signed(stored)):
                return Err(unsupported(source))
            values.append(self.stage_binding(source, stored, prelude, placeholders))
            kinds.append(stored)
        let first = Node(operators.kind, operators.value, operators.token, [operators.children.get(0)])
        let pair = Node(operands.kind, operands.value, operands.token, [...values])
        let gate = Node(expression.kind, expression.value, expression.token, [first, pair])
        let _ = self.stage_binding(gate, 'bool', prelude, placeholders)
        kinds.append('bool')
        for index in 2..operands.children.len():
            values.append(operands.children.get(index))
        let supplied = Node(operands.kind, operands.value, operands.token, values)
        let chain = Node(expression.kind, expression.value, expression.token, [operators, supplied])
        let tail = [Node('ReturnStatement', 'RETURN', expression.token, [chain])]
        let routine = Signature('@expression', expression.token, [], [], kind, tail, GenericParameters())
        let contract = try self.effect_operation(reference)
        let suspension = EffectSuspension(routine, contract, request, [], prelude, prelude, 0, tail, kinds, None)
        let children: list[Node] = [...node.children]
        children.set(0, Node('EffectBranch', '@expression', expression.token, [expression]))
        let handler = Node(node.kind, node.value, node.token, children)
        return self.emit_suspension(handler, clause, kind, suspension, fallback_slot=2, optional_call=true)

    fn stage_literal(self, node: Node, saved: set[string]) -> bool:
        if node.kind == 'Identifier':
            let kind = self.node_kind(node)
            return saved.contains(node.value) and (kind == 'string' or self.suspension_value(kind))
        if node.kind in ['IntegerLiteral', 'StringLiteral', 'TemplateText', 'BooleanLiteral', 'NoneLiteral']:
            return true
        if node.kind != 'StringTemplate':
            return false
        for child in node.children:
            if not self.stage_literal(child, saved):
                return false
        return true

    # A callback that immediately wraps its answer in Ok has no remaining
    # effects. Keep the entire try/catch/finally in the resumption and
    # perform that conversion only on the path returning through resume.
    fn forward_result_try(self, callback: Signature, clause: Node, routine: Signature) -> Option[Node]:
        if callback.body.len() != 2 or sum_parts(callback.return_type).len() != 2:
            return None
        let first = callback.body.get(0)
        let last = callback.body.get(1)
        if (first.kind != 'VariableDeclaration' or first.children.len() == 0 or
            last.kind != 'ReturnStatement' or last.children.len() != 1):
            return None
        let request = first.children.get(first.children.len() - 1)
        let wrapped = last.children.get(0)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != self.effect_key(clause.children.get(1)) or
            wrapped.kind != 'CallExpression' or wrapped.value != 'Ok' or wrapped.children.len() != 1 or
            wrapped.children.get(0).kind != 'Identifier' or wrapped.children.get(0).value != first.value or
            self.node_kind(first) != self.node_kind(request)):
            return None
        let protected = clause.children.get(0)
        let block = protected.children.get(0)
        let steps = self.expose_forwarded_requests(block.children, routine)
        if steps.len() == 0:
            return None
        for index in 0..(steps.len() - 1):
            if not self.terminal_clause_value(steps.get(index), caught=protected.children.len() > 2):
                return None
        for index in 1..protected.children.len():
            if not self.terminal_clause_value(protected.children.get(index)):
                return None
        let returned = steps.get(steps.len() - 1)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let resume_node = returned.children.get(0)
        if (resume_node.kind != 'ResumeExpression' or resume_node.children.len() != 1 or
            self.node_kind(resume_node.children.get(0)) != self.node_kind(request) or
            not self.terminal_clause_value(resume_node.children.get(0))):
            return None
        let result = Node(wrapped.kind, wrapped.value, wrapped.token, resume_node.children)
        steps.set(steps.len() - 1, Node(returned.kind, returned.value, returned.token, [result]))
        let parts: list[Node] = [...protected.children]
        parts.set(0, Node(block.kind, block.value, block.token, steps))
        return Node(protected.kind, protected.value, protected.token, parts)

    # A literal equality guard partitions an exclusive range into a
    # quiet prefix, one request, and a quiet suffix. Keep both loops
    # intact so arithmetic still traps at the original statement.
    fn stage_sparse_range(self, step: Node, operation: string, output: list[Node], placeholders: list[string]) -> bool:
        if step.children.len() != 3 or step.children.get(2).children.len() != 1:
            return false
        let names = step.children.get(0)
        let domain = step.children.get(1)
        let block = step.children.get(2)
        let choice = block.children.get(0)
        if (names.children.len() != 1 or names.children.get(0).kind != 'IdentifierPattern' or
            domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
            choice.kind != 'ConditionalStatement' or choice.children.len() != 2 or
            choice.children.get(0).kind != 'IfStatement' or choice.children.get(1).kind != 'ElseStatement'):
            return false
        let name = names.children.get(0).value
        let arm = choice.children.get(0)
        let fallback = choice.children.get(1).children
        let condition = arm.children.get(0)
        if (not self.literal_index_test(condition, name) or arm.children.get(1).children.len() != 1 or
            fallback.len() != 1 or fallback.get(0).kind != 'AssignmentExpression'):
            return false
        let update = arm.children.get(1).children.get(0)
        if (update.kind != 'AssignmentExpression' or update.token.value != ':=' or update.children.get(0).kind != 'Identifier' or
            update.children.get(0).value == name or not self.suspension_quiet_statement(fallback.get(0), {update.children.get(0).value}, true)):
            return false
        let expression = update.children.get(1)
        if (expression.kind != 'BinaryExpression' or expression.children.get(0).kind != 'Identifier' or
            expression.children.get(0).value != update.children.get(0).value or not self.suspension_value(self.node_kind(expression))):
            return false
        let request = expression.children.get(1)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != operation or self.node_kind(request) != self.node_kind(expression)):
            return false
        let lower = domain.children.get(0)
        let upper = domain.children.get(1)
        let index = condition.children.get(1)
        for bound in [lower, upper, index]:
            if bound.kind != 'IntegerLiteral' or bound.value != '0' and not self.positive_loop_count(bound.value):
                return false
        if int64(index.value) < int64(lower.value) or int64(index.value) >= int64(upper.value):
            return false
        let locals: list[Node] = []
        for previous in output:
            if previous.kind == 'VariableDeclaration' and previous.value == update.children.get(0).value:
                locals.append(previous)
        if locals.len() != 1 or self.node_kind(locals.get(0)) != self.node_kind(expression):
            return false
        let quiet = Node(block.kind, block.value, block.token, fallback)
        if lower.value != index.value:
            let prefix = Node(domain.kind, domain.value, domain.token, [lower, index])
            output.append(Node(step.kind, step.value, step.token, [names, prefix, quiet]))
        let saved = self.stage_binding(expression, self.node_kind(expression), output, placeholders)
        output.append(Node(update.kind, update.value, update.token, [update.children.get(0), saved]))
        if int64(index.value) + 1 < int64(upper.value):
            let resume_at = Node(index.kind, `{int64(index.value) + 1}`, index.token, [])
            let id = key(index.kind, index.token, resume_at.value)
            if self.kinds.get(id) is None:
                placeholders.append(id)
                self.kinds.set(id, Annotation { kind: index.kind, token: index.token, value: resume_at.value, inferred: self.node_kind(index) })
            let suffix = Node(domain.kind, domain.value, domain.token, [resume_at, upper])
            output.append(Node(step.kind, step.value, step.token, [names, suffix, quiet]))
        return true

    fn suspension_quiet_block(self, statements: list[Node], local_names: set[string], in_loop: bool) -> bool:
        for statement in statements:
            # A nested block owns these declarations and releases them
            # before capturing later bindings that reuse the same name.
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration'] and statement.children.len() > 0:
                if not self.tail_capture_quiet(statement.children.get(statement.children.len() - 1)):
                    return false
                continue
            if not self.suspension_quiet_statement(statement, local_names, in_loop):
                return false
        return true

    # A direct mutation of a shared list is a prefix side effect. Run
    # it once before copying the frame, including inside a protected body.
    fn prefix_list_append(self, statement: Node, routine: Signature, saved: list[Node]) -> bool:
        if statement.kind != 'ClassMemberAccess' or statement.children.len() != 1:
            return false
        let member = statement.children.get(0)
        if (member.kind != 'CallExpression' or member.value != 'append' or member.children.len() != 1 or
            not self.stage_literal(member.children.get(0), {}) and not self.tail_capture_quiet(member.children.get(0))):
            return false
        let index = routine.parameter_index(statement.value)
        let kind = index < 0 ? '' : routine.parameter_types.get(index)
        for declaration in saved:
            if declaration.value == statement.value:
                kind := self.node_kind(declaration)
        if list_element(kind) == '':
            return false
        let info = self.kinds.get(key(member.kind, member.token, member.value))
        return info is Annotation and info.reference_module == '@collection' and info.reference_name == kind

    # A clause forwarding one operation straight into another has no
    # work after resume. Keep the protected body's own variables and
    # discard cleanup, replacing the operation only where it is reached.
    fn forward_protected_calls(self, routine: Signature, call: Node, clause: Node, placeholders: list[string]) -> list[Node]:
        let count = clause.children.len() - 2
        let bindings = clause.children.get(count + 1)
        if bindings.children.len() != 1 or routine.parameter_index(call.value) >= 0 or routine.body.len() != 1:
            return []
        let source = self.signatures.get(qualified(self.scope, call.value))
        if (source is not Signature or source.module_name != self.scope or source.parameters.len() != call.children.len() or
            source.return_type != routine.return_type or source.asynchronous or source.measure_group != '' or
            source.generics.names.len() != 0 or source.name == routine.name or self.has_precondition(source)):
            return []
        let names: set[string] = {}
        for index in 0..call.children.len():
            let value = call.children.get(index)
            if (value.kind != 'Identifier' or value.value != source.parameters.get(index).value or
                routine.parameter_index(value.value) < 0 or self.node_kind(value) != source.parameter_types.get(index)):
                return []
            names.add(value.value)
        let action = clause.children.get(count - 1)
        if action.kind == 'ReturnStatement' and action.children.len() == 1:
            action := action.children.get(0)
        if action.kind != 'ResumeExpression' or action.children.len() != 1:
            return []
        let request = action.children.get(0)
        if count == 2:
            let step = clause.children.get(0)
            if (step.kind != 'VariableDeclaration' or step.children.len() == 0 or
                request.kind != 'Identifier' or request.value != step.value):
                return []
            request := step.children.get(step.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 2 or not self.suspension_type(self.node_kind(request)):
            return []
        let argument = request.children.get(0)
        let parameter = bindings.children.get(0).value
        let operation = self.effect_key(clause.children.get(count))
        if (self.effect_key(request.children.get(1)) == operation or not self.suspension_input_call(argument) or
            not self.references_loop_index([argument], parameter)):
            return []
        let prefix: list[Node] = []
        for step in source.body:
            if step.kind != 'TryStatement':
                if (step.kind != 'VariableDeclaration' or step.children.len() == 0 or names.contains(step.value) or
                    routine.parameter_index(step.value) >= 0 or self.references_loop_index([argument], step.value) or
                    not self.suspension_prefix_expression(step.children.get(step.children.len() - 1))):
                    return []
                names.add(step.value)
                prefix.append(step)
                continue
            if (step.children.len() != 2 or step.children.get(1).kind != 'FinallyClause' or
                not self.effect_append_cleanup(step.children.get(1).children, names)):
                return []
            let body: list[Node] = []
            let entered = false
            for command in step.children.get(0).children:
                let actual = command
                if command.kind == 'ClassMemberAccess':
                    let append = self.effect_list_member(command, names, 'append', 1)
                    if append is not Node:
                        return []
                    let text = append.children.get(0)
                    if text.kind != 'StringTemplate' or text.children.len() != 1:
                        return []
                    actual := text.children.get(0)
                else if command.kind != 'PerformExpression':
                    if not self.suspension_quiet_statement(command, names, false) and command.kind != 'ReturnStatement':
                        return []
                    if self.count_effect_requests([command], operation) != 0:
                        return []
                    body.append(command)
                    continue
                if (actual.kind != 'PerformExpression' or actual.children.len() != 2 or self.effect_key(actual.children.get(1)) != operation or
                    not self.stage_literal(actual.children.get(0), {}) or self.node_kind(request) != self.node_kind(actual)):
                    return []
                entered := true
                let forwarded = self.replace_lambda_parameter(request, parameter, actual.children.get(0))
                let saved = self.stage_binding(forwarded, self.node_kind(request), body, placeholders)
                if command is not actual:
                    let member = command.children.get(0)
                    let text = member.children.get(0)
                    let next = Node(text.kind, text.value, text.token, [saved])
                    let append = Node(member.kind, member.value, member.token, [next])
                    body.append(Node(command.kind, command.value, command.token, [append]))
            if not entered:
                return []
            let block = Node('Block', '', step.token, body)
            let suffix: list[Node] = []
            for position in (prefix.len() + 1)..source.body.len():
                let after = source.body.get(position)
                if (after.kind not in ['CallExpression', 'ReturnStatement'] or
                    self.count_effect_requests([after], operation) != 0):
                    return []
                suffix.append(after)
            if suffix.len() == 0:
                prefix.append(Node(step.kind, step.value, step.token, [block, step.children.get(1)]))
            else:
                let tail = Node('Block', '', step.token, suffix)
                prefix.append(Node('EffectBoundTry', '', step.token, [block, step.children.get(1), tail]))
            return prefix
        return []

    # One-item lists and direct unary calls do no work before evaluating
    # their operand. Carry that outer expression to the callee's unique
    # return so conversions are applied independently on every resume.
    fn suspended_result_call(self, wrapper: Signature, invocation: Node) -> Option[EffectForward]:
        if (wrapper.body.len() != 1 or wrapper.parameters.len() != 0 or invocation.children.len() != 0 or
            wrapper.asynchronous or wrapper.measure_group != ''):
            return None
        let returned = wrapper.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let result = returned.children.get(0)
        if result.kind not in ['ListLiteral', 'CallExpression'] or result.children.len() != 1:
            return None
        let call = result.children.get(0)
        if call.kind != 'CallExpression' or self.local_or_global(call.value) is StorageSlot:
            return None
        if result.kind == 'ListLiteral':
            if wrapper.return_type != `list[{self.node_kind(call)}]`:
                return None
        else:
            let converter = self.signatures.get(qualified(self.scope, result.value))
            if (wrapper.name != '@result' or converter is not Signature or converter.module_name != self.scope or
                converter.asynchronous or converter.generics.names.len() != 0 or user_effects(converter) or
                converter.parameter_types != [self.node_kind(call)] or converter.return_type != wrapper.return_type or
                self.local_or_global(result.value) is StorageSlot):
                return None
        let callee = self.suspension_routine(call, self.node_kind(call))
        if (callee is not Signature or callee.asynchronous or callee.parameters.len() != call.children.len() or
            callee.name == wrapper.name or callee.measure_group != ''):
            return None
        let body: list[Node] = [...callee.body]
        let last = body.get(body.len() - 1)
        if last.kind != 'ReturnStatement' or last.children.len() != 1:
            return None
        for index in 0..(body.len() - 1):
            if body.get(index).kind not in ['PerformExpression', 'VariableDeclaration', 'ConstantDeclaration', 'CallExpression', 'TryStatement', 'ForStatement', 'AssignmentExpression']:
                return None
            if self.suspension_contains_return(body.get(index)):
                return None
        let collected = Node(result.kind, result.value, result.token, [last.children.get(0)])
        body.set(body.len() - 1, Node(last.kind, last.value, last.token, [collected]))
        let mapped = Signature(callee.name, callee.token, callee.parameters, callee.parameter_types, wrapper.return_type,
                               body, GenericParameters())
        mapped.module_name := callee.module_name
        mapped.effects := callee.effects
        return EffectForward(mapped, call, last, [])

    fn suspension_contains_return(self, node: Node) -> bool:
        if node.kind == 'ReturnStatement':
            return true
        for child in node.children:
            if self.suspension_contains_return(child):
                return true
        return false

    fn suspension_routine(self, invocation: Node, kind: string) -> Option[Signature]:
        let name = invocation.value
        let routine = self.signatures.get(qualified(self.scope, name))
        if (routine is not Signature or routine.generics.names.len() != 0 or routine.effects.len() == 0 or
            routine.body.len() == 0 or routine.return_type != kind or (kind != 'none' and not self.suspension_type(kind))):
            return None
        let reference = self.kinds.get(key(invocation.kind, invocation.token, name))
        if reference is Annotation and reference.reference_module != '' and reference.reference_module != self.scope:
            return None
        # A frame evaluates any argument. The shapes only move some of them.
        for argument in invocation.children:
            if self.resumable is not ResumableFrames and not self.suspension_input_call(argument):
                return None
        for parameter in routine.parameter_types:
            if not self.suspension_type(parameter):
                return None
        let fixed = self.decorated_suspension_target(routine)
        return fixed is Signature ? fixed : routine

    # Two consecutive protected operations can keep *both* originals
    # suspended while a delegated request is in flight. Only completed
    # copies run the suffix. Discard unwinds the inner scope first.
    fn copied_clause_groups(self, original: list[Node], routine: Signature, nested: Node, placeholders: list[string]) -> list[Node]:
        let call = nested.children.get(0)
        if call.kind != 'CallExpression' or call.children.len() != 0 or routine.parameters.len() != 0:
            return original
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.module_name != self.scope or target.return_type != routine.return_type or
            target.body.len() != 3 or target.asynchronous or target.generics.names.len() != 0 or
            target.measure_group != '' or target.parameters.len() != 0 or self.has_precondition(target)):
            return original
        let returned = target.body.get(2)
        if (returned.kind != 'ReturnStatement' or returned.children.len() != 1 or
            not self.stage_literal(returned.children.get(0), {}) or self.node_kind(returned.children.get(0)) != target.return_type):
            return original
        for index in 0..2:
            let scope = target.body.get(index)
            let clause = nested.children.get(index + 1)
            if (scope.kind != 'TryStatement' or scope.children.len() != 2 or scope.children.get(1).kind != 'FinallyClause' or
                scope.children.get(0).children.len() != 1 or clause.children.len() < 4):
                return original
            for action in scope.children.get(1).children:
                if not self.literal_cleanup_print(action):
                    return original
            let request = scope.children.get(0).children.get(0)
            if (request.kind != 'PerformExpression' or request.children.len() != 2 or
                not self.stage_literal(request.children.get(0), {}) or
                self.effect_key(request.children.get(1)) != self.effect_key(clause.children.get(clause.children.len() - 2))):
                return original
        let first = nested.children.get(1)
        let next = nested.children.get(2)
        let outer = target.body.get(0).children.get(1)
        let inner = target.body.get(1).children.get(1)
        let count = next.children.len() - 2
        let answer = self.delegated_answer([next.children.get(count - 1)])
        if answer is not Node or not self.stage_literal(answer, {}):
            return original
        let operation = ''
        for index in 0..(count - 1):
            let command = next.children.get(index)
            if self.literal_cleanup_print(command):
                continue
            if (command.kind != 'PerformExpression' or command.children.len() != 2 or
                not self.stage_literal(command.children.get(0), {}) or not self.suspension_type(self.node_kind(command))):
                return original
            let key = self.effect_key(command.children.get(1))
            if operation != '' and operation != key:
                return original
            operation := key
        if operation == '':
            return original
        let steps: list[Node] = []
        let names: set[string] = {}
        for index in 0..(first.children.len() - 3):
            let binding = first.children.get(index)
            if self.literal_cleanup_print(binding):
                steps.append(binding)
                continue
            if (binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or binding.value == '_' or
                names.contains(binding.value) or self.node_kind(binding) != routine.return_type):
                return original
            let action = binding.children.get(binding.children.len() - 1)
            if action.kind != 'ResumeExpression' or action.children.len() != 1 or not self.stage_literal(action.children.get(0), {}):
                return original
            names.add(binding.value)
            for step in outer.children:
                steps.append(step)
            for position in 0..(count - 1):
                let command = next.children.get(position)
                if command.kind == 'PerformExpression':
                    let _ = self.stage_binding(command, self.node_kind(command), steps, placeholders)
                else:
                    steps.append(command)
            for step in inner.children:
                steps.append(step)
            let parts: list[Node] = [...binding.children]
            parts.set(parts.len() - 1, returned.children.get(0))
            steps.append(Node(binding.kind, binding.value, binding.token, parts))
        let finish = first.children.get(first.children.len() - 3)
        if (names.len() == 0 or finish.kind != 'ReturnStatement' or finish.children.len() != 1 or
            finish.children.get(0).kind != 'Identifier' or not names.contains(finish.children.get(0).value)):
            return original
        let block = Node('Block', '', call.token, steps)
        let pending = Node(inner.kind, '', inner.token, [...inner.children, ...outer.children])
        let tail = Node('Block', '', finish.token, [finish])
        return [Node('EffectBoundTry', '', nested.token, [block, pending, tail, outer])]

    fn literal_cleanup_print(self, step: Node) -> bool:
        return (step.kind == 'CallExpression' and step.value == 'print' and step.children.len() == 1 and
                self.stage_literal(step.children.get(0), {}) and self.effect_append_cleanup([step], {}))

    # A guarded clause can forward the request following a protected
    # region. Separate the request still owning that region from the one
    # that runs after it closes. Every copied prefix then owns a distinct
    # original while the final tail resume consumes its copy.
    fn guarded_delegate(self, commands: list[Node], routine: Signature, active: Node, placeholders: list[string]) -> list[Node]:
        if (commands.len() > 1 and commands.get(0).kind == 'VariableDeclaration' and
            active.children.len() == 4 and routine.parameters.len() == 1):
            let copied = self.guarded_copy(commands, routine, active, placeholders)
            if copied.len() != 0:
                return copied
        let body = commands
        let clause = active
        let forwarding = false
        if body.len() == 1 and body.get(0).kind == 'ReturnStatement' and body.get(0).children.len() == 1:
            let nested = body.get(0).children.get(0)
            if nested.kind != 'HandleExpression' or nested.children.len() != 2:
                return commands
            let call = nested.children.get(0)
            if call.kind != 'CallExpression' or routine.parameter_index(call.value) >= 0:
                return commands
            let target = self.signatures.get(qualified(self.scope, call.value))
            if (target is not Signature or target.module_name != self.scope or target.asynchronous or target.measure_group != '' or
                target.generics.names.len() != 0 or target.return_type != routine.return_type or
                target.parameters.len() != call.children.len() or self.has_precondition(target)):
                return commands
            for argument in call.children:
                if argument.kind != 'Identifier' or routine.parameter_index(argument.value) < 0:
                    return commands
            body := target.body
            clause := nested.children.get(1)
            forwarding := true
        if body.len() != 3 or clause.children.len() < 5:
            return commands
        let scope = body.get(0)
        let last = body.get(2)
        let count = clause.children.len() - 2
        let names = clause.children.get(count + 1).children
        let branch = clause.children.get(0)
        if (scope.kind != 'TryStatement' or scope.children.len() != 2 or scope.children.get(1).kind != 'FinallyClause' or
            scope.children.get(0).children.len() == 0 or last.kind != 'ReturnStatement' or last.children.len() != 1 or
            not self.stage_literal(last.children.get(0), {}) or names.len() != 1 or
            branch.kind != 'ConditionalStatement' or branch.children.len() != 1):
            return commands
        let prefix = scope.children.get(0)
        let cleanup = scope.children.get(1)
        let initial = prefix.children.get(0)
        let next = body.get(1)
        let parameter = names.get(0).value
        let operation = self.effect_key(clause.children.get(count))
        for request in [initial, next]:
            if (request.kind != 'PerformExpression' or request.children.len() != 2 or
                request.children.get(0).kind != 'StringLiteral' or self.effect_key(request.children.get(1)) != operation):
                return commands
        let condition = branch.children.get(0).children.get(0)
        let taken = branch.children.get(0).children.get(1).children
        if (condition.kind != 'LogicalExpression' or condition.value != '==' or condition.children.len() != 2 or
            condition.children.get(0).kind != 'Identifier' or condition.children.get(0).value != parameter or
            condition.children.get(1).kind != 'StringLiteral' or condition.children.get(1).value != next.children.get(0).value or
            condition.children.get(1).value == initial.children.get(0).value or taken.len() != 2):
            return commands
        let binding = taken.get(0)
        let answer = self.delegated_answer([taken.get(1)])
        if (binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or answer is not Node or
            answer.kind != 'Identifier' or answer.value != binding.value):
            return commands
        let request = binding.children.get(binding.children.len() - 1)
        if (request.kind != 'PerformExpression' or request.children.len() != 2 or request.children.get(0).kind != 'Identifier' or
            request.children.get(0).value != parameter or self.effect_key(request.children.get(1)) == operation or
            not self.suspension_type(self.node_kind(request))):
            return commands
        let dispatched = self.replace_lambda_parameter(request, parameter, next.children.get(0))
        for index in 1..prefix.children.len():
            if not self.literal_cleanup_print(prefix.children.get(index)):
                return commands
        for step in cleanup.children:
            if not self.literal_cleanup_print(step):
                return commands
        if not forwarding:
            let tail = Node('Block', '', last.token, [dispatched, last])
            return [Node('EffectBoundTry', '', scope.token, [prefix, cleanup, tail])]
        let steps: list[Node] = []
        for index in 1..count:
            let action = clause.children.get(index)
            if index == count - 1:
                if action.kind != 'ReturnStatement' or action.children.len() != 1:
                    return commands
                action := action.children.get(0)
            else if self.literal_cleanup_print(action):
                steps.append(action)
                continue
            if (action.kind != 'ResumeExpression' or action.children.len() != 1 or
                action.children.get(0).kind != 'Identifier' or action.children.get(0).value != parameter):
                return commands
            for position in 1..prefix.children.len():
                steps.append(prefix.children.get(position))
            for step in cleanup.children:
                steps.append(step)
            let _ = self.stage_binding(dispatched, self.node_kind(dispatched), steps, placeholders)
        let block = Node('Block', '', scope.token, steps)
        let tail = Node('Block', '', last.token, [last])
        let consumed = Node(cleanup.kind, '', cleanup.token, [])
        return [Node('EffectBoundTry', '', scope.token, [block, cleanup, tail, consumed])]
