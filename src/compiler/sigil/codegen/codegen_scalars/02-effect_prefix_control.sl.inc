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

    # A fallback with no payload can be skipped without evaluating any
    # operation arguments. The option itself already lives in the frame.
    fn suspension_fallback(self, value: Node) -> Option[Node]:
        let node = value
        loop node.kind in ['CallExpression', 'Parenthesized', 'CastExpression'] and node.children.len() > 0:
            node := node.children.get(0)
        if node.kind == 'CoalesceExpression' and node.children.get(0).kind == 'Identifier':
            let fallback = node.children.get(1)
            if fallback.kind == 'PerformExpression' and fallback.children.len() == 1:
                return node
        return None

    fn emit_present_option(self, suspension: EffectSuspension, index: int64, resumption: EffectResumption,
                           slot: string, id: string) -> None:
        let shape = self.effect_storage_type(suspension.frame_kinds)
        let address = self.output(`getelementptr inbounds {shape}, ptr {resumption.frame}, i32 0, i32 {index}`)
        let present = self.output(`load i1, ptr {address}`)
        self.lines.append(`    br i1 {present}, label %effect_present{id}, label %effect_fallback{id}`)
        self.lines.append(`effect_present{id}:`)
        # The original coalesce reads the same immutable option before
        # reaching the operation, so its unused answer is never observed.
        let ty = self.layouts.llvm_type(resumption.returned)
        let arg = self.layouts.payload_type(resumption.argument)
        let context = `ptr {resumption.handlers}, ptr {resumption.signal}, ptr {resumption.frame}`
        let result = self.output(`call {ty} {resumption.callback}({arg} zeroinitializer, {context})`)
        self.lines.append(`    store {ty} {result}, ptr {slot}`)
        self.lines.append(`    br label %effect_coalesced{id}`)
        self.lines.append(`effect_fallback{id}:`)
