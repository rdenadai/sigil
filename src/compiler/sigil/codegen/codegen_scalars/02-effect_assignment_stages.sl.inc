    # Assignment targets in CPS have two times of evaluation. Save a
    # compound operation's old operand before the request; perform the
    # store only in the resumed suffix. This is also the rule for writes
    # used as subexpressions, including the arguments of another call.
    fn normalize_effect_writes(self, routine: Signature, statements: list[Node], operation: string,
                               placeholders: list[string]) -> list[Node]:
        let commands: list[Node] = []
        for statement in statements:
            if not self.contains_suspended_write(statement, operation):
                commands.append(statement)
                continue
            let staged: list[Node] = []
            let replacement = self.stage_write_operand(routine, statement, operation, staged, placeholders)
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
                             'BinaryExpression', 'Parenthesized', 'StringTemplate', 'TupleLiteral', 'CallExpression']:
            return None
        let parts: list[Node] = [...node.children]
        let pending = self.count_effect_requests([node], operation)
        for index in 0..parts.len():
            if pending == 0:
                break
            let child = parts.get(index)
            let count = self.count_effect_requests([child], operation)
            if count == 0:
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
