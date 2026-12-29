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

    # A store occurs in the resumed suffix. Its target must already
    # exist in the saved frame and have no evaluation effects of its own.
    fn suspended_statement_value(self, statement: Node, used: set[string]) -> Option[Node]:
        if statement.children.len() == 0:
            return None
        if statement.kind in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration']:
            return statement.children.get(statement.children.len() - 1)
        if statement.kind in ['DestructuringDeclaration', 'DestructuringAssignment']:
            return statement.children.get(0)
        if statement.kind == 'AssignmentExpression' and statement.token.value == ':=':
            let target = statement.children.get(0)
            if not used.contains(target.value):
                return None
            if target.kind == 'Identifier':
                return statement.children.get(1)
            if target.kind == 'ClassMemberAccess' and target.children.len() == 1:
                let field = target.children.get(0)
                if field.kind == 'ClassMemberAccess' and field.children.len() == 0:
                    return statement.children.get(1)
        return None

    # Only constructor calls with a complete, non-suspending declaration
    # may be evaluated as arguments before the handler is active.
    fn suspension_constructor_input(self, node: Node, identity: string) -> bool:
        let layout = self.layouts.object_layout(self.node_kind(node))
        if layout is not LoweredClass or layout.source.name != identity or layout.source.bases.len() != 0:
            return false
        let constructor = layout.source.methods.get('new')
        return constructor is not ClassMethod or not user_effects(constructor.signature)

    # A zero-argument operation cannot trigger other effects while evaluating
    # its payload. Only walk unconditional first operands of enclosing nodes.
    fn suspension_fallback(self, value: Node, used: set[string]) -> Option[Node]:
        let node = value
        loop node.children.len() > 0:
            if node.kind == 'CoalesceExpression' and node.children.get(0).kind == 'Identifier':
                let fallback = node.children.get(1)
                if fallback.kind == 'PerformExpression' and fallback.children.len() == 1:
                    return node
            if node.kind == 'SafeMemberExpression' and node.children.get(0).kind == 'Identifier':
                let call = node.children.get(1)
                if call.kind != 'CallExpression':
                    return None
                for argument in call.children:
                    let input = argument.kind == 'SpreadExpression' ? argument.children.get(0) : argument
                    let request = self.first_effect_suspension(input, used)
                    if request is Node and request.children.len() == 1:
                        return Node(node.kind, node.value, node.token, [node.children.get(0), request, call, argument])
                    if (input.kind in ['NamedArgument', 'TypeArguments'] or
                        not self.suspension_input_call(input) or not self.suspension_type(self.node_kind(input))):
                        return None
                return None
            if node.kind not in ['CallExpression', 'Parenthesized', 'CastExpression', 'BinaryExpression', 'CoalesceExpression']:
                break
            node := node.children.get(0)
        return None

    # A method argument to the left of a request is evaluated only once,
    # and only if the receiver is present. Preserve spread tuple ownership.
    fn capture_optional_arguments(self, node: Node, fallback: Node, saved: list[Node],
                                  frame_kinds: list[string]) -> Node:
        let parts: list[Node] = [...node.children]
        if node is fallback.children.get(2):
            for index in 0..parts.len():
                let item = parts.get(index)
                if item is fallback.children.get(3):
                    break
                let spread = item.kind == 'SpreadExpression'
                let input = spread ? item.children.get(0) : item
                let name = `@suspended.optional.{index}`
                saved.append(Node('SuspensionInput', name, input.token, [input, fallback.children.get(0)]))
                frame_kinds.append(self.node_kind(input))
                let placeholder = Node('Identifier', name, input.token, [])
                parts.set(index, spread ? Node(item.kind, item.value, item.token, [placeholder]) : placeholder)
        else:
            let index: int64 = 0
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration', 'SafeMemberExpression', 'AssignmentExpression']:
                index := parts.len() - 1
            parts.set(index, self.capture_optional_arguments(parts.get(index), fallback, saved, frame_kinds))
        return Node(node.kind, node.value, node.token, parts)

    fn capture_suspension_input(self, binding: Node, expected: string, shape: string,
                                index: int64) -> Result[None, CodegenError]:
        let input = binding.children.get(0)
        let guarded = binding.children.len() > 1
        let id = self.next_label()
        if guarded:
            let receiver = self.values.get(binding.children.get(1).value)
            if receiver is not StorageSlot:
                return Err(unsupported(binding))
            let present = self.output(`load i1, ptr {receiver.address}`)
            self.save_suspension_value('%frame', shape, index, Operand { kind: expected, value: 'zeroinitializer' })
            self.lines.append(`    br i1 {present}, label %arg_present{id}, label %arg_done{id}`)
            self.lines.append(`arg_present{id}:`)
        let argument = try self.convert(try self.expression(input), expected, input)
        self.save_suspension_value('%frame', shape, index, Operand { ...argument, value: self.retain(argument) })
        if guarded:
            self.lines.append(`    br label %arg_done{id}`)
            self.lines.append(`arg_done{id}:`)
        return Ok(None)

    fn emit_option_guard(self, suspension: EffectSuspension, index: int64, resumption: EffectResumption,
                         slot: string, id: string, optional_call: bool) -> None:
        let shape = self.effect_storage_type(suspension.frame_kinds)
        let address = self.output(`getelementptr inbounds {shape}, ptr {resumption.frame}, i32 0, i32 {index}`)
        let present = self.output(`load i1, ptr {address}`)
        let skip = optional_call ? self.output(`xor i1 {present}, true`) : present
        self.lines.append(`    br i1 {skip}, label %effect_skip{id}, label %effect_fallback{id}`)
        self.lines.append(`effect_skip{id}:`)
        # The original expression reads the same immutable option before
        # reaching the operation, so its unused answer is never observed.
        let ty = self.layouts.llvm_type(resumption.returned)
        let arg = self.layouts.payload_type(resumption.argument)
        let context = `ptr {resumption.handlers}, ptr {resumption.signal}, ptr {resumption.frame}`
        let result = self.output(`call {ty} {resumption.callback}({arg} zeroinitializer, {context})`)
        self.lines.append(`    store {ty} {result}, ptr {slot}`)
        self.lines.append(`    br label %effect_coalesced{id}`)
        self.lines.append(`effect_fallback{id}:`)
