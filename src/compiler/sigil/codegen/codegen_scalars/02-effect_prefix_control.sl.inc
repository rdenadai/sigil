    fn suspension_prefix_control(self, statement: Node, saved: list[Node]) -> bool:
        if statement.kind not in ['LoopStatement', 'ForStatement', 'ConditionalStatement']:
            return false
        let local_names: set[string] = {}
        for declaration in saved:
            let kind = self.node_kind(declaration)
            if self.suspension_value(kind) or kind == 'string':
                local_names.add(declaration.value)
        return self.suspension_quiet_statement(statement, local_names, false)

    fn suspension_quiet_statement(self, statement: Node, local_names: set[string], in_loop: bool) -> bool:
        if statement.kind == 'LoopStatement':
            for condition in statement.children.get(0).children:
                if not self.tail_capture_quiet(condition):
                    return false
            return self.suspension_quiet_block(statement.children.get(1).children, local_names, true)
        if statement.kind == 'ForStatement':
            let source = statement.children.get(1)
            if source.kind != 'RangeExpression':
                return false
            for bound in source.children:
                if not self.tail_capture_quiet(bound):
                    return false
            return self.suspension_quiet_block(statement.children.get(2).children, local_names, true)
        if statement.kind == 'ConditionalStatement':
            for branch in statement.children:
                let alternate = branch.kind == 'ElseStatement'
                if not alternate and not self.tail_capture_quiet(branch.children.get(0)):
                    return false
                let body = alternate ? branch.children : branch.children.get(1).children
                if not self.suspension_quiet_block(body, local_names, in_loop):
                    return false
            return true
        if statement.kind in ['BreakStatement', 'ContinueStatement']:
            return in_loop
        if statement.kind == 'AssignmentExpression':
            let target = statement.children.get(0)
            return (target.kind == 'Identifier' and target.value in local_names and
                    self.tail_capture_quiet(statement.children.get(1)))
        if statement.kind == 'CallExpression' and statement.value == 'print':
            for argument in statement.children:
                if not self.tail_capture_quiet(argument):
                    return false
            return true
        return false

    fn suspension_quiet_block(self, statements: list[Node], local_names: set[string], in_loop: bool) -> bool:
        for statement in statements:
            if not self.suspension_quiet_statement(statement, local_names, in_loop):
                return false
        return true

    # An earlier operation may be handled by a sibling tail clause. Run
    # that loop in the prefix callback, before any continuation is cloned.
    fn suspension_prefix_loop(self, node: Node, operations: set[string]) -> bool:
        if node.kind == 'PerformExpression':
            return self.suspension_prefix_perform(node, operations)
        if node.kind not in ['ForStatement', 'ForBindings', 'Block', 'RangeExpression', 'Identifier', 'IdentifierPattern',
                             'IntegerLiteral', 'CallExpression', 'ClassMemberAccess', 'ReceiverMember']:
            return false
        if node.kind == 'CallExpression' and node.value not in ['append', 'print']:
            return false
        for child in node.children:
            if not self.suspension_prefix_loop(child, operations):
                return false
        return true

    # Save earlier arguments at their point of evaluation. Computing them
    # in the resumed call would repeat their side effects on every branch.
    fn suspension_call_arguments(self, call: Node, used: set[string], saved: list[Node],
                                 frame_kinds: list[string]) -> Option[Node]:
        let target = self.signatures.get(qualified(self.scope, call.value))
        if (target is not Signature or target.generics.names.len() != 0 or target.asynchronous or
            call.children.len() != target.parameters.len() or self.local_or_global(call.value) is StorageSlot):
            return None
        let captured: list[Node] = []
        let arguments: list[Node] = []
        for index in 0..call.children.len():
            let argument = call.children.get(index)
            if self.first_effect_suspension(argument, used) is Node:
                if index == 0:
                    return None
                for position in 0..index:
                    saved.append(captured.get(position))
                    frame_kinds.append(target.parameter_types.get(position))
                for rest in index..call.children.len():
                    arguments.append(call.children.get(rest))
                return Node(call.kind, call.value, call.token, arguments)
            if (argument.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or
                not self.suspension_type(target.parameter_types.get(index)) or
                not self.suspension_input_call(argument)):
                return None
            let name = `@suspended.argument.{index}`
            captured.append(Node('SuspensionInput', name, argument.token, [argument]))
            arguments.append(Node('Identifier', name, argument.token, []))
        return None
