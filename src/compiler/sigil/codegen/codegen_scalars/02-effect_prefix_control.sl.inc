    fn suspension_prefix_control(self, statement: Node, saved: list[Node]) -> bool:
        if statement.kind == 'ConditionalStatement' and statement.value == '@effect.copy':
            return true
        if statement.kind == 'TryStatement' and statement.value == '@effect.prepare':
            return true
        if statement.kind == 'MatchStatement':
            return self.quiet_print_match(statement)
        if statement.kind not in ['LoopStatement', 'ForStatement', 'ConditionalStatement', 'AssignmentExpression']:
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
            let global_slot = self.global_slots.get(qualified(self.scope, target.value))
            let shared = not in_loop and global_slot is StorageSlot and global_slot.kind == self.node_kind(target)
            return (target.kind == 'Identifier' and (target.value in local_names or shared) and
                    (self.tail_capture_quiet(statement.children.get(1)) or self.closed_loop_handler(statement.children.get(1), local_names)))
        if statement.kind == 'CallExpression' and statement.value == 'print':
            for argument in statement.children:
                if not self.tail_capture_quiet(argument):
                    return false
            return true
        return false

    fn suspension_prefix_loop(self, node: Node, operations: set[string]) -> bool:
        if node.kind == 'PerformExpression':
            return self.suspension_prefix_perform(node, operations)
        if node.kind == 'AssignmentExpression' and node.children.get(0).kind == 'Identifier':
            return self.suspension_prefix_loop(node.children.get(1), operations)
        if node.kind not in ['ForStatement', 'ForBindings', 'Block', 'RangeExpression', 'Identifier', 'IdentifierPattern',
                             'IntegerLiteral', 'BinaryExpression', 'CallExpression', 'ClassMemberAccess', 'ReceiverMember',
                             'BooleanLiteral', 'StringLiteral', 'StringTemplate', 'TemplateText', 'CharLiteral', 'ByteLiteral']:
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
    # A zero-argument operation cannot trigger other effects while evaluating
    # its payload. Only walk unconditional first operands of enclosing nodes.
    fn suspension_fallback(self, value: Node, used: set[string], routine: Option[Signature] = None) -> Option[Node]:
        let node = value
        let conditional = value.kind == 'LogicalExpression' and value.token.value in ['and', 'or']
        if conditional:
            let flag = value.children.get(0)
            if flag.kind != 'Identifier' or routine is not Signature:
                return None
            if not self.suspended_condition(flag, routine, used):
                return None
            node := value.children.get(1)
        if node.kind == 'MatchExpression':
            node := node.children.get(0)
        loop node.children.len() > 0:
            if not conditional and node.kind == 'CoalesceExpression' and node.children.get(0).kind == 'Identifier':
                let fallback = node.children.get(1)
                if fallback.kind == 'PerformExpression' and fallback.children.len() == 1:
                    return node
            if node.kind == 'SafeMemberExpression' and node.children.get(0).kind in ['Identifier', 'PerformExpression']:
                let performed = node.children.get(0).kind == 'PerformExpression'
                if conditional and performed:
                    return None
                let call = node.children.get(1)
                if call.kind != 'CallExpression':
                    return None
                for argument in call.children:
                    let input = argument.kind == 'SpreadExpression' ? argument.children.get(0) : argument
                    let request = self.first_effect_suspension(input, used)
                    if request is Node and request.children.len() == 1:
                        return Node(node.kind, node.value, node.token, [node.children.get(0), request, call, argument])
                    if (conditional or performed or input.kind in ['NamedArgument', 'TypeArguments'] or
                        not self.suspension_input_call(input) or not self.suspension_type(self.node_kind(input))):
                        return None
                return None
            if node.kind == 'LogicalExpression' and node.token.value in ['==', '!=', '<', '<=', '>', '>=']:
                node := node.children.get(0)
                continue
            if node.kind not in ['CallExpression', 'Parenthesized', 'CastExpression', 'BinaryExpression', 'CoalesceExpression']:
                break
            node := node.children.get(0)
        return None

    # A direct handler can supply the receiver before the resumable
    # argument. Store that one result, including its ownership, in the frame.
    fn capture_guard_receiver(self, receiver: Node, routine: Signature, operations: set[string],
                              saved: list[Node], kinds: list[string]) -> int64:
        if receiver.kind == 'PerformExpression':
            let kind = self.node_kind(receiver)
            if (option_part(kind) == '' or not self.suspension_type(kind) or
                not self.suspension_prefix_perform(receiver, operations)):
                return -1
            saved.append(Node('SuspensionInput', '@suspended.receiver', receiver.token, [receiver]))
            kinds.append(kind)
            return kinds.len() - 1
        for index in 0..saved.len():
            if saved.get(index).value == receiver.value:
                return routine.parameters.len() + index
        return routine.parameter_index(receiver.value)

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
            if node.kind == 'LogicalExpression' and node.token.value in ['and', 'or']:
                index := 1
            if node.kind == 'SafeMemberExpression' and parts.get(0).kind == 'PerformExpression':
                parts.set(0, Node('Identifier', '@suspended.receiver', parts.get(0).token, []))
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
                         slot: string, id: string, optional_call: bool, condition: Option[Node] = None,
                         environment: string = '') -> None:
        let shape = self.effect_storage_type(suspension.frame_kinds)
        let address = self.output(`getelementptr inbounds {shape}, ptr {resumption.frame}, i32 0, i32 {index}`)
        let present = self.suspension_gate_open(suspension.request, address)
        let skip = optional_call ? self.output(`xor i1 {present}, true`) : present
        if condition is Node:
            let position = self.condition_slot(suspension, condition.children.get(0))
            let field = self.output(`getelementptr inbounds {shape}, ptr {resumption.frame}, i32 0, i32 {position}`)
            let flag = self.output(`load i1, ptr {field}`)
            let shorted = condition.token.value == 'or' ? flag : self.output(`xor i1 {flag}, true`)
            skip := self.output(`or i1 {skip}, {shorted}`)
        self.lines.append(`    br i1 {skip}, label %effect_skip{id}, label %effect_fallback{id}`)
        self.lines.append(`effect_skip{id}:`)
        # The original expression reads the same immutable option before
        # reaching the operation, so its unused answer is never observed.
        let ty = self.layouts.llvm_type(resumption.returned)
        let arg = self.layouts.payload_type(resumption.argument)
        let context = `ptr {resumption.handlers}, ptr {resumption.signal}, ptr {resumption.frame}`
        if environment != '':
            context := `{context}, ptr {environment}`
        let result = self.invoke_split(ty, resumption.callback, `{arg} zeroinitializer, {context}`)
        self.lines.append(`    store {self.layouts.payload_type(resumption.returned)} {result}, ptr {slot}`)
        self.lines.append(`    br label %effect_coalesced{id}`)
        self.lines.append(`effect_fallback{id}:`)

    fn suspension_prefix_perform(self, node: Node, operations: set[string]) -> bool:
        if node.kind != 'PerformExpression' or operations.len() == 0:
            return false
        let count = node.children.len() - 1
        if not operations.contains(self.effect_key(node.children.get(count))):
            return false
        for index in 0..count:
            if not self.suspension_input_call(node.children.get(index)):
                return false
        return true

    fn suspension_remainder(self, wrapped: Option[Node], statements: list[Node], consumed: int64,
                            replacement: Option[Node] = None) -> list[Node]:
        let remaining: list[Node] = []
        for index in consumed..statements.len():
            remaining.append(statements.get(index))
        if replacement is Node:
            remaining.set(0, replacement)
        if wrapped is Node:
            if wrapped.kind == 'EffectBoundTry':
                # The stored result remains in scope after cleanup. A
                # completed handler may also have pending resume suffixes.
                let cleanup = wrapped.children.get(wrapped.children.len() == 4 ? 3 : 1)
                let closed = Node('EffectCleanup', '', cleanup.token, cleanup.children)
                return [...remaining, closed, ...wrapped.children.get(2).children]
            let body = wrapped.children.get(0)
            let resumed = Node(body.kind, body.value, body.token, remaining)
            return [Node(wrapped.kind, wrapped.value, wrapped.token, [resumed, wrapped.children.get(1)])]
        return remaining

    # Build the operand path before changing the frame. In particular an
    # unsupported path must not leave partially captured arguments behind.
    fn capture_expression_prefix(self, statement: Node, value: Node, saved: list[Node],
                                 kinds: list[string], arguments_only: bool = false) -> Option[EffectAppendStage]:
        let pattern = statement.kind in ['DestructuringDeclaration', 'DestructuringAssignment']
        if not pattern and statement.kind not in ['ReturnStatement', 'VariableDeclaration', 'ConstantDeclaration']:
            return None
        let captures: list[Node] = []
        let split = self.split_eager_operand(value, captures, arguments_only=arguments_only)
        if split is not EffectAppendStage:
            return None
        let parts: list[Node] = [...statement.children]
        parts.set(pattern ? 0 : parts.len() - 1, split.statement)
        for input in captures:
            saved.append(input)
            kinds.append(self.node_kind(input.children.get(0)))
        return EffectAppendStage(Node(statement.kind, statement.value, statement.token, parts), split.request)

    # Evaluate all operands to the left of the suspension once. The resumed
    # expression still computes later operands and executes the call itself.
    fn split_eager_operand(self, node: Node, captures: list[Node], arguments_only: bool = false) -> Option[EffectAppendStage]:
        if node.kind == 'PerformExpression' and not arguments_only:
            return EffectAppendStage(node, node)
        if node.kind == 'CallExpression':
            let target = self.signatures.get(qualified(self.scope, node.value))
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if (target is not Signature or info is not Annotation or info.reference_module != self.scope or
                info.reference_name != node.value or target.generics.names.len() != 0 or target.asynchronous or
                target.parameters.len() != node.children.len()):
                return None
        else if node.kind == 'LogicalExpression':
            if node.token.value not in ['<', '>', '==', '!=', '<=', '>=']:
                return None
        else if node.kind not in ['PerformExpression', 'BinaryExpression', 'Parenthesized', 'CastExpression', 'ListLiteral', 'ArrayLiteral', 'RecordLiteral', 'TupleLiteral', 'MapLiteral', 'MapEntry']:
            return None
        let parts: list[Node] = [...node.children]
        let limit = arguments_only ? node.children.len() - 1 : node.children.len()
        for index in 0..limit:
            let field = node.children.get(index)
            let named = node.kind == 'RecordLiteral' and field.kind == 'NamedArgument' and field.children.len() == 1
            let part = named ? field.children.get(0) : field
            if part.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments', 'TypeAnnotation']:
                return None
            if not self.suspension_input_call(part):
                let nested = self.split_eager_operand(part, captures)
                if nested is not EffectAppendStage:
                    return None
                let value = named ? Node(field.kind, field.value, field.token, [nested.statement]) : nested.statement
                parts.set(index, value)
                return EffectAppendStage(Node(node.kind, node.value, node.token, parts), nested.request)
            if not self.suspension_type(self.node_kind(part)):
                return None
            let name = `@suspended.operand.{part.token.line}.{part.token.column}.{captures.len()}`
            captures.append(Node('SuspensionInput', name, part.token, [part]))
            let placeholder = Node('Identifier', name, part.token, [])
            parts.set(index, named ? Node(field.kind, field.value, field.token, [placeholder]) : placeholder)
        return None

    fn block_with_frame_inputs(self, body: list[Node], bindings: list[Node], kinds: list[string],
                               offset: int64) -> Result[bool, CodegenError]:
        # Synthetic names are private to this callback. Its annotation map
        # is shared by the whole module, so remove entries after emission.
        let placeholders: list[string] = []
        for index in 0..bindings.len():
            let binding = bindings.get(index)
            if binding.kind == 'SuspensionInput':
                let id = key('Identifier', binding.token, binding.value)
                placeholders.append(id)
                let stored = kinds.get(offset + index)
                self.kinds.set(id, Annotation { kind: 'Identifier', token: binding.token,
                                                        value: binding.value, inferred: stored })
        let emitted = self.block(body, scoped=false)
        for id in placeholders:
            let _ = self.kinds.remove(id)
        return emitted

    fn suspension_value(self, kind: string) -> bool:
        return scalar(kind) and kind != 'none' and not self.needs_storage(kind)

    fn suspension_type(self, kind: string) -> bool:
        # Payloads travel by value. The ordinary slot binder retains every
        # managed component when the frame is entered by a continuation.
        return kind != 'none' and self.layouts.available(kind)

    fn suspension_prefix_expression(self, node: Node) -> bool:
        if node.kind == 'CallExpression' and node.value == 'input' and node.children.len() == 0:
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@blocking-input':
                return true
        if node.kind in ['EffectWriteInput', 'EffectListSnapshot', 'EffectDefaultSlot']:
            return true
        if node.kind == 'MatchExpression' and node.value == '@match.answer':
            return self.suspension_input_call(node)
        if node.kind == 'MatchExpression' and node.value == '@match.gate':
            return true
        if node.kind in ['RecordLiteral', 'MatrixLiteral', 'TernaryExpression', 'MatchExpression'] and self.suspension_input_call(node):
            return self.suspension_type(self.node_kind(node))
        if node.kind in ['TemplateText', 'NoneLiteral']:
            return true
        if node.kind == 'CallExpression' and self.suspension_input_call(node):
            return true
        if node.kind not in ['Identifier', 'IntegerLiteral', 'BooleanLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral',
                             'StringLiteral', 'StringTemplate', 'ListLiteral', 'ArrayLiteral', 'TupleLiteral', 'JunctionLiteral', 'CastExpression',
                             'UnaryExpression', 'BinaryExpression', 'Parenthesized', 'LogicalExpression']:
            return false
        if not self.suspension_type(self.node_kind(node)):
            return false
        for part in node.children:
            if not self.suspension_prefix_expression(part):
                return false
        return true

    fn keep_suspension_prefix(self, frame: string, suspension: EffectSuspension) -> None:
        let shape = self.effect_storage_type(suspension.frame_kinds)
        let start = suspension.forwarding is None ? suspension.computation.parameters.len() : self.suspension_offset(suspension)
        let end = suspension.frame_kinds.len()
        if suspension.stages.len() > 0:
            # Later stages borrow their additional slots from the synchronous
            # caller. The original frame only owns the initial prefix.
            end := start + suspension.bindings.len()
        for index in start..end:
            let kind = suspension.frame_kinds.get(index)
            if self.needs_storage(kind):
                let address = self.output(`getelementptr inbounds {shape}, ptr {frame}, i32 0, i32 {index}`)
                self.managed_slots.append(StorageSlot { kind: kind, address: address })

    # A match selects a continuation only after the first answer arrives.
    # Re-enter the handler on the selected arm, preserving its local pattern
    # bindings. Do not move an enclosing capture across a function boundary.
    fn wrap_suspended_match_arms(self, suspension: EffectSuspension, node: Node, clause: Node, operation: string) -> bool:
        let statements = suspension.remainder
        if statements.len() != 2 or self.substitutions.len() != 0:
            return false
        let first = statements.get(0)
        let last = statements.get(1)
        if (first.kind != 'VariableDeclaration' or first.children.get(first.children.len() - 1).kind != 'PerformExpression' or
            last.kind != 'ReturnStatement' or last.children.len() != 1):
            return false
        let dispatch = last.children.get(0)
        if dispatch.kind != 'MatchExpression' or not self.suspension_input_call(dispatch.children.get(0)):
            return false
        if self.clause_capture_names(clause).len() != 0:
            return false
        let parts = [dispatch.children.get(0)]
        let changed = false
        for index in 1..dispatch.children.len():
            let arm = dispatch.children.get(index)
            if arm.children.len() != 2:
                return false
            let body = arm.children.get(1)
            let count = self.count_effect_requests([body], operation)
            let subject = body
            if count == 1:
                subject := Node('EffectBranch', `@branch.{body.token.line}.{body.token.column}`, body.token, [body])
            else if count == 0:
                let target = self.signatures.get(qualified(self.scope, body.value))
                if body.kind != 'CallExpression' or target is not Signature or not user_effects(target):
                    parts.append(arm)
                    continue
                if (target.name == suspension.computation.name or target.body.len() != 2 or
                    target.body.get(0).kind != 'VariableDeclaration' or target.body.get(1).kind != 'ReturnStatement' or
                    self.count_effect_requests(target.body, operation) != 1 or not self.suspension_input_call(target.body.get(1))):
                    return false
            else:
                return false
            if self.node_kind(body) != suspension.computation.return_type:
                return false
            let handled = Node(node.kind, node.value, node.token, [subject, clause])
            parts.append(Node(arm.kind, arm.value, arm.token, [arm.children.get(0), handled]))
            changed := true
        if changed:
            let selection = Node(dispatch.kind, dispatch.value, dispatch.token, parts)
            suspension.remainder := [first, Node(last.kind, last.value, last.token, [selection])]
        return changed

    fn handle_match_suspension(self, node: Node, clause: Node, kind: string) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let active: set[string] = {}
        let body = self.explicit_record_defaults(subject.children.get(0), active)
        let captures: set[string] = {}
        self.collect_lambda_captures(body, {}, captures)
        let parameters: list[Node] = []
        let kinds: list[string] = []
        for name in captures:
            let slot = self.values.get(name)
            if slot is not StorageSlot or not self.suspension_type(slot.kind):
                return Err(unsupported(body))
            parameters.append(Node('Identifier', name, body.token, []))
            kinds.append(slot.kind)
        let request = self.aggregate_stage_request(body, captures)
        if request is None and body.kind == 'ClassMemberAccess':
            request := self.first_effect_suspension(body, captures)
        let reference = clause.children.get(clause.children.len() - 2)
        if self.count_effect_requests([body], self.effect_key(reference)) != 1:
            return Err(unsupported(body))
        let saved: list[Node] = []
        let frame_kinds = kinds.clone()
        let returned = Node('ReturnStatement', '', body.token, [body])
        if request is None:
            let split = self.capture_expression_prefix(returned, body, saved, frame_kinds)
            if split is not EffectAppendStage:
                return Err(unsupported(body))
            returned := split.statement
            request := split.request
        if request is not Node or self.effect_key(request.children.get(request.children.len() - 1)) != self.effect_key(reference):
            return Err(unsupported(body))
        for index in 0..(request.children.len() - 1):
            if not self.suspension_input_call(request.children.get(index)):
                return Err(unsupported(request))
        let operation = try self.effect_operation(reference)
        let routine = Signature(subject.value, body.token, parameters, kinds, kind, [returned], GenericParameters())
        let suspension = EffectSuspension(routine, operation, request, [], [], saved, 0, [returned], frame_kinds, None)
        return self.emit_suspension(node, clause, kind, suspension)

    fn save_match_inputs(self, signature: Signature, frame: string, frame_type: string) -> Result[None, CodegenError]:
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let slot = self.values.get(parameter.value)
            if slot is not StorageSlot:
                return Err(unsupported(parameter))
            let argument = self.hold_argument(self.load_slot(slot, slot.kind))
            self.save_suspension_value(frame, frame_type, index, argument)
        return Ok(None)

    fn clause_capture_names(self, clause: Node) -> list[string]:
        let excluded: set[string] = {}
        let captures: set[string] = {}
        for binding in clause.children.get(clause.children.len() - 1).children:
            excluded.add(binding.value)
        for index in 0..(clause.children.len() - 2):
            let statement = clause.children.get(index)
            self.collect_lambda_captures(statement, excluded, captures)
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                excluded.add(statement.value)
        let names: list[string] = []
        for name in captures:
            names.append(name)
        names.sort()
        return names

    fn wrap_suspended_choices(self, suspension: EffectSuspension, node: Node, clause: Node, operation: string) -> bool:
        let statements = suspension.remainder
        if statements.len() != 1 or self.substitutions.len() != 0 or statements.get(0).kind != 'ReturnStatement':
            return false
        let returned = statements.get(0)
        let choice = returned.children.get(0)
        if choice.kind != 'TernaryExpression' or self.count_effect_requests([choice.children.get(0)], operation) != 1:
            return false
        if self.clause_capture_names(clause).len() != 0:
            return false
        let parts = [choice.children.get(0)]
        for index in 1..3:
            let body = choice.children.get(index)
            let count = self.count_effect_requests([body], operation)
            if count == 0:
                parts.append(body)
            else if count == 1:
                let subject = Node('EffectBranch', `@choice.{body.token.line}.{body.token.column}`, body.token, [body])
                parts.append(Node(node.kind, node.value, node.token, [subject, clause]))
            else:
                return false
        let result = Node(choice.kind, choice.value, choice.token, parts)
        suspension.remainder := [Node(returned.kind, returned.value, returned.token, [result])]
        return true

    fn suspension_input_call(self, node: Node) -> bool:
        if node.kind == 'LambdaExpression':
            # The closure is allocated now; its body only runs if invoked.
            let kind = self.node_kind(node)
            return callable_parts(kind).len() > 0 and self.suspension_type(kind)
        if node.kind == 'ReceiverMember' and node.children.len() == 2 and node.children.get(1).kind == 'ClassMemberAccess' and node.children.get(1).children.len() == 0:
            let value = node.children.get(0)
            return self.layouts.record_layout(self.node_kind(value)) is LoweredRecord and self.suspension_input_call(value)
        if node.kind in ['EffectWriteInput', 'EffectListSnapshot', 'EffectDefaultSlot'] or self.matrix_stage(node, 'get'):
            return true
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '' and info.variant != '' and self.layouts.enum_layout(self.node_kind(node)) is EnumLayout:
                return true
            let member = node.children.get(0)
            if member.kind == 'ClassMemberAccess' and member.children.len() == 0 and info is Annotation:
                return self.suspension_type(self.node_kind(node))
            if member.kind == 'CallExpression' and member.value == 'len' and member.children.len() == 0:
                let receiver = self.values.get(node.value)
                if receiver is StorageSlot and receiver.kind.starts_with('list['):
                    return true
        if node.kind in ['PerformExpression', 'HandleExpression', 'ResumeExpression', 'AbortExpression', 'TryExpression',
                         'IndexedCall', 'ReceiverMember', 'ClassMemberAccess', 'LambdaExpression']:
            return false
        if node.kind == 'CallExpression':
            let reference = self.kinds.get(key(node.kind, node.token, node.value))
            if reference is Annotation and reference.reference_module == '@new':
                if not self.suspension_constructor_input(node):
                    return false
            else:
                if reference is Annotation and reference.reference_module != '' and reference.reference_module != self.scope:
                    return false
                let target = self.signatures.get(qualified(self.scope, node.value))
                if target is Signature:
                    if user_effects(target) or target.asynchronous:
                        return false
                else if node.value not in ['print', 'complex', 'Ok', 'Err', 'int32', 'len']:
                    return false
        for child in node.children:
            if not self.suspension_input_call(child):
                return false
        return true

    # Follow a branch only when the tested literal is fixed for this
    # invocation. Leave the original conditional in the continuation so
    # its conversions, patterns and suffixes remain in their own scopes.
    fn branch_request(self, node: Node, constants: map[string, Node], saved: set[string]) -> Option[Node]:
        if node.kind == 'AssignmentExpression' and node.token.kind == ':=' and self.direct_effect_target(node.children.get(0)):
            return self.branch_request(node.children.get(1), constants, saved)
        if node.kind == 'PerformExpression':
            return node
        if node.kind == 'TernaryExpression':
            let condition = node.children.get(0)
            let known = condition.kind == 'Identifier' ? constants.get(condition.value) : condition
            if known is Node and known.kind == 'BooleanLiteral':
                return self.branch_request(node.children.get(known.value == 'true' ? 1 : 2), constants, saved)
            return self.branch_request(condition, constants, saved)
        if node.kind in ['MatchExpression', 'MatchStatement']:
            let subject = node.children.get(0)
            if subject.kind == 'PerformExpression':
                return subject
            let known = subject.kind == 'Identifier' ? constants.get(subject.value) : subject
            if known is not Node or known.kind not in ['BooleanLiteral', 'IntegerLiteral']:
                return None
            let first = node.children.get(1)
            let pattern = first.children.get(0)
            if first.children.len() == 3 and pattern.kind in ['WildcardPattern', 'IdentifierPattern']:
                return self.branch_request(first.children.get(1), {}, saved)
            if (first.children.len() != 2 or pattern.kind != known.kind or pattern.value != known.value):
                return None
            return self.branch_request(first.children.get(1), constants, saved)
        if node.kind == 'ConditionalStatement':
            for branch in node.children:
                if branch.kind == 'ElseStatement':
                    return None
                let condition = branch.children.get(0)
                if condition.kind != 'BooleanLiteral' or condition.value != 'false':
                    return self.branch_request(condition, constants, saved)
            return None
        if (node.kind == 'LogicalExpression' and node.token.value not in ['and', 'or'] and
            self.stage_literal(node.children.get(0), saved)):
            return self.branch_request(node.children.get(1), constants, saved)
        if node.kind in ['CallExpression', 'ListLiteral', 'ArrayLiteral', 'Parenthesized', 'CastExpression', 'LogicalExpression']:
            if node.children.len() == 0:
                return None
            return self.branch_request(node.children.get(0), constants, saved)
        if node.kind not in ['StringTemplate', 'BinaryExpression']:
            return None
        for part in node.children:
            if self.stage_literal(part, saved):
                continue
            return self.branch_request(part, constants, saved)
        return None

    # Synchronous callbacks can borrow the enclosing slots. Share the
    # clause's lexical environment across every stage, separately from
    # both the continuation frame and the active handler chain.
    fn clause_environment(self, clause: Node, outer: string, shared: list[string] = []) -> Result[string, CodegenError]:
        let names = shared.len() == 0 ? self.clause_capture_names(clause) : shared
        let shape = `[{names.len() + 2} x ptr]`
        let environment = self.entry_slot(shape)
        self.lines.append(`    store ptr {outer}, ptr {environment}`)
        # Distinguish an explicit abort from a clause's ordinary return.
        # Only the active handler shares this flag across its pending frames.
        let stopped = self.entry_slot('i1')
        self.lines.append(`    store i1 false, ptr {stopped}`)
        let address = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {names.len() + 1}`)
        self.lines.append(`    store ptr {stopped}, ptr {address}`)
        for index in 0..names.len():
            let slot = self.values.get(names.get(index))
            if slot is not StorageSlot:
                return Err(unsupported(clause))
            let field = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 {index + 1}`)
            self.lines.append(`    store ptr {slot.address}, ptr {field}`)
        return Ok(environment)

    fn invoke_split(self, ty: string, callback: string, arguments: string) -> string:
        let call = `call {ty} {callback}({arguments})`
        if ty == 'void':
            self.lines.append(`    {call}`)
            return '0'
        return self.output(call)

    # A sibling operation with only literal None inputs and a tail resume has
    # neither pre-resume effects nor a pending suffix. Replace direct
    # requests only, leaving nested handler scopes and closures alone.
    fn inline_literal_answers(self, node: Node, clause: Node, statements: list[Node]) -> list[Node]:
        let answers: map[string, Node] = {}
        for index in 1..node.children.len():
            let other = node.children.get(index)
            if other is clause or other.children.len() != 3:
                continue
            let action = other.children.get(0)
            if action.kind != 'ResumeExpression' or action.children.len() != 1:
                continue
            let value = action.children.get(0)
            if value.kind in ['BooleanLiteral', 'IntegerLiteral', 'StringLiteral'] or (
                value.kind == 'StringTemplate' and value.children.len() == 1 and value.children.get(0).kind == 'TemplateText'):
                answers.set(self.effect_key(other.children.get(1)), value)
        if answers.len() == 0:
            return statements
        let body: list[Node] = []
        for statement in statements:
            body.append(self.replace_literal_answer(statement, answers))
        return body

    fn replace_literal_answer(self, node: Node, answers: map[string, Node]) -> Node:
        if node.children.len() == 0 or node.kind in ['HandleExpression', 'LambdaExpression', 'FunctionDeclaration']:
            return node
        if node.kind == 'PerformExpression':
            # Skip only a literal. A call returning None must still run.
            for index in 0..(node.children.len() - 1):
                if node.children.get(index).kind != 'NoneLiteral':
                    return node
            let value = answers.get(self.effect_key(node.children.get(node.children.len() - 1)))
            if value is Node and self.node_kind(node) == self.node_kind(value):
                return value
            return node
        let parts: list[Node] = []
        let changed = false
        for part in node.children:
            let replacement = self.replace_literal_answer(part, answers)
            changed := changed or replacement is not part
            parts.append(replacement)
        return changed ? Node(node.kind, node.value, node.token, parts) : node

    # An unused operation needs no continuation at all. Limit this proof
    # to builtins and literal branches, without indirect calls or writes
    # to the parameter used to select a branch.
    fn inactive_request(self, nodes: list[Node], operation: string, constants: map[string, Node]) -> bool:
        for node in nodes:
            if node.kind == 'PerformExpression':
                if self.effect_key(node.children.get(node.children.len() - 1)) == operation:
                    return false
            else if node.kind == 'TernaryExpression':
                let condition = node.children.get(0)
                if condition.kind != 'Identifier':
                    return false
                let selected = constants.get(condition.value)
                if selected is not Node or selected.kind != 'BooleanLiteral':
                    return false
                if not self.inactive_request([node.children.get(selected.value == 'true' ? 1 : 2)], operation, constants):
                    return false
                continue
            else if node.kind == 'CallExpression':
                if node.value == 'print':
                    if node.children.len() != 1 or self.node_kind(node.children.get(0)) != 'string':
                        return false
                else if node.value not in ['len', 'int32']:
                    return false
                if self.signatures.get(qualified(self.scope, node.value)) is Signature:
                    return false
            else if node.kind in ['ConstantDeclaration', 'VariableDeclaration']:
                if constants.contains(node.value):
                    return false
            else if node.kind == 'AssignmentExpression':
                if node.children.get(0).kind != 'Identifier' or constants.contains(node.children.get(0).value):
                    return false
            else if node.kind == 'ForStatement':
                if node.children.len() != 3 or self.node_kind(node.children.get(1)) not in ['list[string]', 'string']:
                    return false
            else if node.kind == 'IdentifierPattern':
                if constants.contains(node.value):
                    return false
            else if node.kind not in ['EffectReceiver', 'EffectCleanup', 'TryStatement', 'FinallyClause', 'EffectBoundTry', 'ForBindings',
                                  'TypeAnnotation', 'ReturnStatement', 'Identifier', 'StringTemplate', 'TemplateText',
                                  'LogicalExpression', 'BinaryExpression', 'IntegerLiteral', 'BooleanLiteral', 'StringLiteral',
                                  'LoopStatement', 'Condition', 'Block', 'OperationReference', 'OperationName']:
                return false
            if not self.inactive_request(node.children, operation, constants):
                return false
        return true

    # A catch returning directly to the same destination can re-enter the
    # handler with its own pattern binding. Do not turn a pending finally
    # or a captured handler local into a separate dynamic scope.
    fn protected_returns(self, commands: list[Node], handler: Node, clause: Node, kind: string, operation: string) -> list[Node]:
        if self.substitutions.len() != 0 or self.count_effect_requests(commands, operation) < 2:
            return commands
        let steps: list[Node] = [...commands]
        for position in 0..steps.len():
            let statement = steps.get(position)
            if (statement.kind != 'TryStatement' or statement.children.len() < 2 or
                statement.children.get(statement.children.len() - 1).kind == 'FinallyClause' or
                self.count_effect_requests([statement.children.get(0)], operation) != 1 or self.clause_capture_names(clause).len() != 0):
                continue
            let branches: list[Node] = [...statement.children]
            for index in 1..branches.len():
                let branch = branches.get(index)
                let last = branch.children.len() - 1
                let block = branch.children.get(last)
                if block.kind != 'Block' or block.children.len() != 1:
                    continue
                let returned = block.children.get(0)
                if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                    continue
                let value = returned.children.get(0)
                if self.node_kind(value) != kind or self.count_effect_requests([value], operation) != 1:
                    continue
                let subject = Node('EffectBranch', `@catch.{value.token.line}.{value.token.column}`, value.token, [value])
                let handled = Node(handler.kind, handler.value, handler.token, [subject, clause])
                let result = Node(returned.kind, returned.value, returned.token, [handled])
                let parts: list[Node] = [...branch.children]
                parts.set(last, Node(block.kind, block.value, block.token, [result]))
                branches.set(index, Node(branch.kind, branch.value, branch.token, parts))
            steps.set(position, Node(statement.kind, statement.value, statement.token, branches))
        return steps
