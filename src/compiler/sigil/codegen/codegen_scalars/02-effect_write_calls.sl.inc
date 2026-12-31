    # Inline only an explicitly checked field access through one concrete
    # argument. The read or update preceding the operation belongs to the
    # caller's prefix. A read after it runs on each separate resumption.
    fn project_write_calls(self, node: Node, operation: string, placeholders: list[string]) -> Node:
        if node.kind in ['Parenthesized', 'BinaryExpression', 'ListLiteral', 'StringTemplate']:
            let parts: list[Node] = []
            for part in node.children:
                parts.append(self.project_write_calls(part, operation, placeholders))
            return Node(node.kind, node.value, node.token, parts)
        if node.kind != 'CallExpression' or node.children.len() != 1 or node.children.get(0).kind != 'Identifier':
            return node
        let argument = node.children.get(0)
        let target = self.suspension_routine(node, self.node_kind(node))
        if (target is not Signature or target.parameters.len() != 1 or target.asynchronous or target.measure_group != '' or
            target.parameter_types.get(0) != self.node_kind(argument) or target.body.len() != 2 or
            self.layouts.object_layout(self.node_kind(argument)) is not LoweredClass or
            self.count_effect_requests(target.body, operation) != 1):
            return node
        let parameter = target.parameters.get(0).value
        let result = target.body.get(1)
        if result.kind != 'ReturnStatement' or result.children.len() != 1:
            return node
        let first = target.body.get(0)
        let value = result.children.get(0)
        if first.kind == 'PerformExpression':
            if not self.constant_write_request(first) or not self.parameter_field(value, parameter):
                return node
            let read = self.redirect_field(value, argument, placeholders)
            return Node('EffectWriteCall', '', node.token, [first, read])
        if (first.kind != 'AssignmentExpression' or first.children.len() != 2 or
            not self.parameter_field(first.children.get(0), parameter) or first.children.get(1).kind != 'IntegerLiteral' or
            not signed(self.node_kind(first)) or value.kind != 'StringTemplate' or value.children.len() != 2 or
            not self.parameter_field(value.children.get(0), parameter) or not self.constant_write_request(value.children.get(1))):
            return node
        let dest = self.redirect_field(first.children.get(0), argument, placeholders)
        let read = self.redirect_field(value.children.get(0), argument, placeholders)
        let store = Node(first.kind, first.value, first.token, [dest, first.children.get(1)])
        let text = Node(value.kind, value.value, value.token, [read, value.children.get(1)])
        return Node('EffectWriteCall', '', node.token, [store, text])

    fn constant_write_request(self, node: Node) -> bool:
        if node.kind != 'PerformExpression':
            return false
        for position in 0..(node.children.len() - 1):
            if node.children.get(position).kind not in ['StringLiteral', 'IntegerLiteral', 'BooleanLiteral']:
                return false
        return true

    fn parameter_field(self, node: Node, name: string) -> bool:
        return node.kind == 'ClassMemberAccess' and node.value == name and self.direct_effect_target(node)

    fn redirect_field(self, field: Node, receiver: Node, placeholders: list[string]) -> Node:
        let access = Node(field.kind, receiver.value, field.token, field.children)
        return self.staged_member(access, self.node_kind(field), placeholders)

    # The range index is unused. For short literal ranges, expose each
    # update as its own stage, including the actual evaluation of arguments
    # whose value is None. Longer or indexed loops use the fold path.
    fn unroll_template_writes(self, commands: list[Node], operation: string) -> list[Node]:
        if commands.len() != 3 or commands.get(0).kind != 'VariableDeclaration' or self.node_kind(commands.get(0)) != 'string':
            return commands
        let iteration = commands.get(1)
        if (iteration.kind != 'ForStatement' or iteration.children.len() != 3 or
            iteration.children.get(0).children.len() != 1 or iteration.children.get(2).children.len() != 1):
            return commands
        let index = iteration.children.get(0).children.get(0)
        let domain = iteration.children.get(1)
        let action = iteration.children.get(2).children.get(0)
        if (index.kind != 'IdentifierPattern' or self.references_loop_index([action], index.value) or
            domain.kind != 'RangeExpression' or domain.value != '..' or domain.children.len() != 2 or
            action.kind != 'AssignmentExpression' or action.token.kind != ':=' or action.children.len() != 2 or
            action.children.get(0).kind != 'Identifier' or action.children.get(0).value != commands.get(0).value or
            action.children.get(1).kind != 'StringTemplate' or self.count_effect_requests([action], operation) != 1):
            return commands
        let lower = domain.children.get(0)
        let upper = domain.children.get(1)
        if (lower.kind != 'IntegerLiteral' or lower.value != '0' or upper.kind != 'IntegerLiteral' or
            not self.positive_loop_count(upper.value) or int64(upper.value) > 8):
            return commands
        let steps = [commands.get(0)]
        for _ in 0..int64(upper.value):
            steps.append(action)
        steps.append(commands.get(2))
        return steps
