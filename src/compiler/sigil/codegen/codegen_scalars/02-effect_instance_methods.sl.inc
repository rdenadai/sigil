    # Only inline a method when all possible receivers use its definition.
    # Each continuation has a slot of its own for the same retained object.
    fn suspension_method(self, subject: Node, kind: string, interpolation: bool = false) -> Option[Signature]:
        if subject.children.len() != 1:
            return None
        let member = subject.children.get(0)
        let slot = self.local_or_global(subject.value)
        if member.kind != 'CallExpression' or slot is not StorageSlot:
            return None
        let concrete = self.effect_receivers.get(slot.address, slot.kind)
        let layout = self.layouts.object_layout(concrete)
        if layout is not LoweredClass or not interpolation and concrete == slot.kind and layout.bindings.len() != 0:
            return None
        let method = layout.method(member.value)
        let owner = layout.methods.get(member.value)
        if (method is not ClassMethod or owner is not ClassLayout or method.is_static or
            owner.module_name != self.scope or owner.name != layout.source.name):
            return None
        for unit in self.layouts.modules.values():
            let records = unit.analysis.records
            for name, parents in records.class_ancestors:
                if parents.contains(owner.name):
                    let child = records.class_layouts.get(name)
                    if child is ClassLayout and child.methods.contains(member.value):
                        return None
        let signature = method.signature
        if (signature.generics.names.len() != 0 or signature.body.len() == 0 or
            not user_effects(signature) or signature.asynchronous or
            not self.suspension_type(kind) or self.has_precondition(signature)):
            return None
        let commands = signature.body
        let receiver_kind = concrete
        if concrete != slot.kind:
            let source = self.source_body
            if (source is not list[Node] or self.effect_factory_binding_written(source, subject.value) or
                signature.parameters.len() != 0 or member.children.len() != 0):
                return None
            let witness = self.protocol_receiver_body(slot, kind, member, signature)
            if witness.len() != 0:
                commands := witness
                receiver_kind := slot.kind
            else if signature.return_type != kind or layout.bindings.len() != 0:
                return None
        else if signature.return_type != kind:
            return None
        for argument in member.children:
            if not self.suspension_input_call(argument):
                return None
        let receiver = Node('Parameter', 'self', signature.token, [])
        let routine = Signature(signature.name, signature.token, [receiver, ...signature.parameters],
                                [receiver_kind, ...signature.parameter_types], kind, commands, signature.generics)
        routine.module_name := self.scope
        routine.effects := signature.effects
        return routine

    fn save_method_frame(self, subject: Node, frame: string, shape: string, receiver_kind: string) -> Result[None, CodegenError]:
        let slot = self.local_or_global(subject.value)
        if slot is not StorageSlot:
            return Err(unsupported(subject))
        let layout = self.layouts.object_layout(self.effect_receivers.get(slot.address, slot.kind))
        if layout is not LoweredClass:
            return Err(unsupported(subject))
        let member = subject.children.get(0)
        let method = layout.method(member.value)
        if method is not ClassMethod:
            return Err(unsupported(subject))
        let receiver = self.hold_argument(self.load_slot(slot, receiver_kind))
        self.save_suspension_value(frame, shape, 0, receiver)
        if method.signature.parameters.len() == 0 and member.children.len() == 0:
            return Ok(None)
        let label = class_symbol(slot.kind, `method.{member.value}`)
        let values = try self.call_arguments(member, method.signature, self.scope, label, receiver)
        for index in 0..values.len():
            self.save_suspension_value(frame, shape, index + 1, values.get(index))
        return Ok(None)

    # A receiver already in the continuation frame can be read again without
    # replaying any operation. Expose a direct zero-input default at the call
    # site so each resume supplies its result to the original virtual call.
    fn protocol_default_request(self, call: Node, routine: Signature) -> Option[Node]:
        if call.kind != 'ClassMemberAccess' or call.children.len() != 1:
            return None
        let index = routine.parameter_index(call.value)
        let member = call.children.get(0)
        if index < 0 or member.kind != 'CallExpression' or member.children.len() != 0:
            return None
        let layout = self.layouts.protocol_layout(routine.parameter_types.get(index))
        if layout is not LoweredProtocol:
            return None
        let method = layout.source.methods.get(member.value)
        if method is not ClassMethod or method.signature.module_name != self.scope or method.signature.parameters.len() != 1:
            return None
        let parameter = method.signature.parameters.get(0)
        if parameter.children.len() != 2:
            return None
        let request = parameter.children.get(1)
        if request.kind != 'PerformExpression' or request.children.len() != 1:
            return None
        let explicit = Node(member.kind, member.value, member.token, [request])
        return Node(call.kind, call.value, call.token, [explicit])

    # A constructor may suspend between field writes. The allocation and
    # field defaults belong to its entry, not to the resumed continuation.
    # As with an instance method, snapshots share the original receiver.
    fn handle_constructor_suspension(self, node: Node, clause: Node, kind: string,
                                     placeholders: list[string]) -> Result[Operand, CodegenError]:
        let layout = self.layouts.object_layout(kind)
        if layout is not LoweredClass or layout.source.module_name != self.scope:
            return Err(unsupported(clause))
        let constructor = layout.source.methods.get('new')
        if constructor is not ClassMethod or not constructor.available:
            return Err(unsupported(clause))
        let signature = constructor.signature
        let subject = node.children.get(0)
        let supplied: int64 = 0
        for index in 0..subject.children.len():
            let argument = subject.children.get(index)
            if argument.kind == 'TypeArguments' or (subject.kind == 'IndexedCall' and index == subject.children.len() - 1):
                continue
            if not self.suspension_input_call(argument):
                return Err(unsupported(argument))
            supplied += 1
        if supplied != signature.parameters.len():
            return Err(unsupported(subject))
        let target = clause.children.get(clause.children.len() - 2)
        let operation = self.effect_key(target)
        let prefix: list[Node] = []
        let remainder: list[Node] = []
        let request: Option[Node] = None
        let commands = try self.constructor_commands(layout, constructor, placeholders)
        if node.children.len() > 2:
            commands := self.inline_literal_answers(node, clause, commands)
        let saved: list[Node] = []
        let kinds = [kind, ...signature.parameter_types]
        for command in commands:
            let statement = command
            let declaration = statement.kind in ['VariableDeclaration', 'ConstantDeclaration']
            let value = statement
            if statement.kind == 'AssignmentExpression' and statement.children.len() == 2:
                let field = statement.children.get(0)
                if field.kind != 'ClassMemberAccess' or field.value != 'self' or field.children.len() != 1:
                    return Err(unsupported(field))
                value := statement.children.get(1)
            else if declaration and statement.children.len() > 0:
                value := statement.children.get(statement.children.len() - 1)
            else if statement.kind != 'CallExpression' or statement.value != 'print':
                return Err(unsupported(statement))
            if request is None and self.count_effect_requests([value], operation) != 0:
                if value.kind == 'PerformExpression':
                    request := value
                else:
                    let stage = self.capture_expression_prefix(statement, value, saved, kinds)
                    if stage is not EffectAppendStage:
                        return Err(unsupported(statement))
                    request := stage.request
                    statement := stage.statement
            else if not self.constructor_input(value):
                return Err(unsupported(value))
            if request is None:
                prefix.append(statement)
                if declaration:
                    saved.append(statement)
                    kinds.append(self.node_kind(statement))
            else:
                remainder.append(statement)
        if request is not Node or self.count_effect_requests(commands, operation) != 1:
            return Err(unsupported(clause))
        let receiver = Node('Parameter', 'self', signature.token, [])
        let returned = Node('Identifier', 'self', signature.token, [])
        let id = key(returned.kind, returned.token, returned.value)
        if self.kinds.get(id) is not None:
            return Err(unsupported(subject))
        self.kinds.set(id, Annotation { kind: returned.kind, value: returned.value, token: returned.token, inferred: kind })
        placeholders.append(id)
        remainder.append(Node('ReturnStatement', 'RETURN', signature.token, [returned]))
        let entry = Signature('@new', signature.token, [receiver, ...signature.parameters],
                              [kind, ...signature.parameter_types], kind, signature.body, signature.generics)
        entry.module_name := self.scope
        entry.effects := signature.effects
        let provider = self.suspension_emitter(None)
        provider.substitutions := layout.bindings
        let contract = try self.effect_operation(target)
        let frame = EffectSuspension(entry, contract, request, [], prefix, saved, 0, remainder, kinds, None)
        return self.emit_suspension(node, clause, kind, frame, provider=provider)

    fn constructor_input(self, node: Node) -> bool:
        if self.suspension_input_call(node) or self.suspension_prefix_expression(node):
            return true
        if node.kind == 'ClassMemberAccess' and node.value == 'self' and node.children.len() == 1:
            let field = node.children.get(0)
            return field.kind == 'ClassMemberAccess' and field.children.len() == 0
        if node.kind == 'BinaryExpression':
            return self.constructor_input(node.children.get(0)) and self.constructor_input(node.children.get(1))
        if node.kind == 'CallExpression' and node.value == 'print' and node.children.len() == 1:
            return self.signatures.get(qualified(self.scope, 'print')) is None and self.constructor_input(node.children.get(0))
        return false

    # Construct the linear part of the concrete C3 chain. A parent's
    # default arguments are local bindings, so a suspension saves earlier
    # managed values without evaluating their expressions on each resume.
    fn constructor_commands(self, layout: LoweredClass, method: ClassMethod,
                            placeholders: list[string]) -> Result[list[Node], CodegenError]:
        let commands: list[Node] = []
        for index in 0..layout.fields.len():
            let field = layout.fields.get(index)
            if not suspending_default(field.initializer_effects):
                continue
            if index + 1 != layout.fields.len() or layout.field_owners.get(index) != layout.source.name:
                return Err(unsupported(field.node))
            let value = field.node.children.get(field.node.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
            let member = Node('ClassMemberAccess', field.node.value, field.node.token, [])
            let target = Node('ClassMemberAccess', 'self', field.node.token, [member])
            let token = Token { ...field.node.token, kind: ':=', value: ':=' }
            commands.append(Node('AssignmentExpression', '', token, [target, value]))
        let body = method.signature.body
        if layout.parent_constructor == '':
            return Ok([...commands, ...body])
        let first: int64 = 0
        let supplied: list[Node] = []
        if body.len() > 0 and body.get(0).kind == 'CallExpression' and body.get(0).value == 'super':
            first := 1
            supplied := body.get(0).children
        else if method.synthetic and method.signature.parameters.len() != 0:
            return Err(unsupported(method.node))
        let names: set[string] = {}
        for parameter in method.signature.parameters:
            names.add(parameter.value)
        let position: int64 = 0
        let pending: list[Node] = []
        for index in 1..layout.source.order.len():
            let owner = self.layouts.object_layout(layout.source.order.get(index))
            if owner is not LoweredClass or owner.source.module_name != self.scope:
                return Err(unsupported(method.node))
            let parent = owner.source.methods.get('new')
            if parent is not ClassMethod or parent.synthetic:
                continue
            if owner.bindings.len() > 0:
                return Err(unsupported(parent.node))
            let signature = parent.signature
            for slot in 0..signature.parameters.len():
                let parameter = signature.parameters.get(slot)
                if not names.add(parameter.value) or (position >= supplied.len() and parameter.children.len() != 2):
                    return Err(unsupported(parameter))
                let argument = position < supplied.len() ? supplied.get(position) : parameter.children.get(1)
                position += 1
                let binding = Node('VariableDeclaration', parameter.value, parameter.token, [parameter.children.get(0), argument])
                let id = key(binding.kind, binding.token, binding.value)
                if self.kinds.get(id) is not None:
                    return Err(unsupported(binding))
                self.kinds.set(id, Annotation { kind: binding.kind, value: binding.value, token: binding.token,
                                                inferred: signature.parameter_types.get(slot) })
                placeholders.append(id)
                commands.append(binding)
            # An explicit cooperative super consumes the unvisited C3
            # suffix. Its caller's remaining writes run on the way back.
            if signature.body.len() > 0 and signature.body.get(0).kind == 'CallExpression' and signature.body.get(0).value == 'super':
                if not layout.named_dispatch or signature.body.get(0).children.len() != 0:
                    return Err(unsupported(parent.node))
                let tail: list[Node] = []
                for step in 1..signature.body.len():
                    tail.append(signature.body.get(step))
                pending := [...tail, ...pending]
            else:
                if not layout.named_dispatch and owner.parent_constructor != '':
                    return Err(unsupported(parent.node))
                for statement in signature.body:
                    commands.append(statement)
        for statement in pending:
            commands.append(statement)
        if position < supplied.len():
            return Err(unsupported(method.node))
        for index in first..body.len():
            commands.append(body.get(index))
        return Ok(commands)

    fn save_constructor_frame(self, subject: Node, kind: string, frame: string, shape: string) -> Result[None, CodegenError]:
        let layout = self.layouts.object_layout(kind)
        if layout is not LoweredClass:
            return Err(unsupported(subject))
        let method = layout.source.methods.get('new')
        if method is not ClassMethod:
            return Err(unsupported(subject))
        let signature = method.signature
        let callee = class_symbol(kind, 'factory')
        let arguments = try self.call_arguments(subject, signature, self.scope, callee, bindings=signature.class_bindings)
        let instance = self.hold_argument(self.allocate_instance(layout))
        try self.initialize_fields(instance, layout, pause_at_request=true)
        self.save_suspension_value(frame, shape, 0, instance)
        for index in 0..arguments.len():
            self.save_suspension_value(frame, shape, index + 1, arguments.get(index))
        return Ok(None)

    # An immutable protocol binding with a known witness can keep the pair
    # intact when the implementation returns the receiver. Reusing the
    # original pair preserves the concrete type tag, including generic
    # instantiations, and the normal conversion wraps Option[Self].
    fn protocol_receiver_body(self, slot: StorageSlot, kind: string, member: Node, signature: Signature) -> list[Node]:
        let layout = self.layouts.protocol_layout(slot.kind)
        if layout is not LoweredProtocol or signature.body.len() != 2:
            return []
        let required = layout.source.methods.get(member.value)
        if (required is not ClassMethod or required.signature.return_type not in ['$Self', 'Option[$Self]'] or
            protocol_return_kind(required.signature.return_type, slot.kind) != kind):
            return []
        let first = signature.body.get(0)
        let last = signature.body.get(1)
        if (last.kind != 'ReturnStatement' or last.children.len() != 1 or
            last.children.get(0).kind != 'Identifier' or last.children.get(0).value != 'self'):
            return []
        let request = first
        if first.kind == 'VariableDeclaration':
            request := first.children.get(first.children.len() - 1)
        if request.kind != 'PerformExpression' or self.references_loop_index([request], 'self'):
            return []
        let pair = Node('EffectReceiver', 'self', last.token, [])
        return [first, Node(last.kind, last.value, last.token, [pair])]

    # Only a leading interpolation can be expanded without evaluating a
    # prefix. A direct request independent of self has no receiver state to
    # retain. All later interpolations belong to the resumed continuation.
    fn expose_template_receiver(self, subject: Node) -> Node:
        for index in 0..subject.children.len():
            let part = subject.children.get(index)
            if part.kind == 'TemplateText':
                continue
            if part.kind != 'Identifier':
                return subject
            let member = Node('CallExpression', 'to_string', part.token, [])
            let call = Node('ClassMemberAccess', part.value, part.token, [member])
            let method = self.suspension_method(call, 'string', interpolation=true)
            if method is not Signature or method.body.len() != 1:
                return subject
            let returned = method.body.get(0)
            if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                return subject
            let request = returned.children.get(0)
            if request.kind != 'PerformExpression' or request.children.len() != 1:
                return subject
            let parts: list[Node] = [...subject.children]
            parts.set(index, request)
            return Node(subject.kind, subject.value, subject.token, parts)
        return subject

    # Instance folds keep the receiver in slot zero. Advancing a branch
    # copies its countdown, while field writes remain visible to siblings.
    fn receiver_loop(self, node: Node, clause: Node, kind: string, computation: Signature,
                     statements: list[Node], reference: Node) -> Result[Operand, CodegenError]:
        let iteration = statements.get(0)
        let finish = statements.get(1)
        let operation = try self.effect_operation(reference)
        if (not self.suspension_value(kind) or operation.parameter_types.len() != 0 or
            not self.suspension_value(operation.return_type) or iteration.children.len() != 3 or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1 or
            finish.children.get(0).kind != 'ClassMemberAccess' or finish.children.get(0).value != 'self' or
            self.node_kind(finish.children.get(0)) != kind or not self.constructor_input(finish.children.get(0))):
            return Err(unsupported(clause))
        let bounds = iteration.children.get(1)
        let bindings = iteration.children.get(0).children
        let steps = iteration.children.get(2).children
        if (bounds.kind != 'RangeExpression' or bounds.value != '..' or bounds.children.len() != 2 or
            bounds.children.get(0).kind != 'IntegerLiteral' or bounds.children.get(0).value != '0' or
            bounds.children.get(1).kind != 'IntegerLiteral' or not self.positive_loop_count(bounds.children.get(1).value) or
            bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or
            self.references_loop_index(steps, bindings.get(0).value) or steps.len() < 2):
            return Err(unsupported(iteration))
        let first = steps.get(0)
        if first.kind != 'VariableDeclaration' or first.children.len() == 0:
            return Err(unsupported(first))
        let request = first.children.get(first.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 1 or self.effect_key(request.children.get(0)) != self.effect_key(reference):
            return Err(unsupported(request))
        for index in 1..steps.len():
            let update = steps.get(index)
            if (update.kind != 'AssignmentExpression' or update.children.len() != 2 or
                update.children.get(0).kind != 'ClassMemberAccess' or update.children.get(0).value != 'self' or
                not self.constructor_input(update.children.get(1))):
                return Err(unsupported(update))
        let kinds = [...computation.parameter_types, 'int64']
        let frame = EffectSuspension(computation, operation, request, [], [], [], 0, [finish], kinds, None)
        let stage = Node('FeedbackStage', bounds.children.get(1).value, iteration.token, steps)
        frame.stages := [EffectAppendStage(stage, request)]
        return self.emit_suspension(node, clause, kind, frame)

    # Select the destination arm while the receiver is still in its
    # entry state. The condition is local to this suspended call, but the
    # field write is visible to the handler after every resume.
    fn guarded_receiver_write(self, commands: list[Node], operation: string, placeholders: list[string], routine: Signature) -> list[Node]:
        if commands.len() != 1 or commands.get(0).kind != 'ReturnStatement' or commands.get(0).children.len() != 1:
            return commands
        let returned = commands.get(0)
        let choice = returned.children.get(0)
        if choice.kind == 'StringTemplate':
            return self.receiver_template_fields(commands, routine, choice, operation, placeholders)
        if choice.kind not in ['TernaryExpression', 'MatchExpression'] or choice.children.len() != 3:
            return commands
        let condition = choice.children.get(0)
        let action = choice.children.get(1)
        let fallback = choice.children.get(2)
        if choice.kind == 'MatchExpression':
            if (action.children.len() != 2 or action.children.get(0).kind != 'IntegerLiteral' or
                fallback.children.len() != 2 or fallback.children.get(0).kind != 'WildcardPattern' or
                not self.direct_effect_target(condition) or not signed(self.node_kind(condition))):
                return commands
            let yes = Node('BooleanLiteral', 'true', action.token, [])
            let no = Node('BooleanLiteral', 'false', fallback.token, [])
            condition := Node('MatchExpression', '@match.gate', choice.token, [
                condition, Node(action.kind, action.value, action.token, [action.children.get(0), yes]),
                Node(fallback.kind, fallback.value, fallback.token, [fallback.children.get(0), no])])
            action := action.children.get(1)
            fallback := fallback.children.get(1)
        else if (condition.kind != 'LogicalExpression' or condition.children.len() != 2 or
                 not self.direct_effect_target(condition.children.get(0)) or condition.children.get(1).kind != 'IntegerLiteral' or
                 not signed(self.node_kind(condition.children.get(0)))):
            return commands
        if (action.kind != 'AssignmentExpression' or action.token.kind != ':=' or not self.direct_effect_target(action.children.get(0)) or
            self.count_effect_requests(commands, operation) != 1):
            return commands
        let request = action.children.get(1)
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != operation or not self.suspension_value(self.node_kind(request))):
            return commands
        if choice.kind == 'MatchExpression':
            let id = key(condition.kind, condition.token, condition.value)
            placeholders.append(id)
            self.kinds.set(id, Annotation { kind: condition.kind, token: condition.token, value: condition.value, inferred: 'bool' })
        let result: list[Node] = []
        let input = Node('EffectWriteInput', '', condition.token, [condition])
        let selected = self.stage_binding(input, 'bool', result, placeholders)
        let answer = self.gated_answer(request, result, placeholders)
        let assigned = Node(action.kind, action.value, action.token, [action.children.get(0), answer])
        let branch = Node('TernaryExpression', '@receiver.write', choice.token, [selected, assigned, fallback])
        let site = key(branch.kind, branch.token, branch.value)
        placeholders.append(site)
        self.kinds.set(site, Annotation { kind: branch.kind, token: branch.token, value: branch.value, inferred: self.node_kind(choice) })
        result.append(Node(returned.kind, returned.value, returned.token, [branch]))
        return result

    # A generic forwarding function can pass the actual receiver and
    # arguments straight through to an inherited method. Reuse its frame
    # only when no subclass could dispatch to a different implementation.
    fn specialized_receiver_frame(self, routine: Signature, clause: Node) -> Option[EffectSuspension]:
        if routine.body.len() != 1 or routine.parameters.len() == 0 or self.has_precondition(routine):
            return None
        let returned = routine.body.get(0)
        if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
            return None
        let receiver = returned.children.get(0)
        if (receiver.kind != 'ClassMemberAccess' or receiver.children.len() != 1 or
            receiver.value != routine.parameters.get(0).value):
            return None
        let member = receiver.children.get(0)
        let layout = self.layouts.object_layout(routine.parameter_types.get(0))
        if (layout is not LoweredClass or member.kind != 'CallExpression' or
            member.children.len() + 1 != routine.parameters.len()):
            return None
        let owner = layout.methods.get(member.value)
        let method = layout.method(member.value)
        if owner is not ClassLayout or owner.module_name != self.scope or method is not ClassMethod or method.is_static:
            return None
        let signature = method.signature
        if (signature.body.len() == 0 or signature.parameters.len() != member.children.len() or
            signature.generics.names.len() != 0 or signature.asynchronous or signature.measure_group != '' or
            self.has_precondition(signature) or not user_effects(signature)):
            return None
        for unit in self.layouts.modules.values():
            let records = unit.analysis.records
            for name, parents in records.class_ancestors:
                if parents.contains(owner.name):
                    let child = records.class_layouts.get(name)
                    if child is ClassLayout and child.methods.contains(member.value):
                        return None
        for index in 0..member.children.len():
            let item = member.children.get(index)
            if item.kind != 'Identifier' or item.value != routine.parameters.get(index + 1).value:
                return None
        let first = signature.body.get(0)
        if (first.kind != 'CallExpression' or first.value != 'print' or first.children.len() != 1 or
            self.signatures.get(qualified(self.scope, 'print')) is Signature):
            return None
        let request = first.children.get(0)
        let target = self.effect_key(clause.children.get(clause.children.len() - 2))
        if (request.kind != 'PerformExpression' or request.children.len() != 1 or
            self.effect_key(request.children.get(0)) != target or self.count_effect_requests(signature.body, target) != 1):
            return None
        let operation = match self.effect_operation(request.children.get(0)):
            Ok(value) => value
            Err(_) => None
        if operation is not Signature:
            return None
        let saved = self.substitutions
        self.substitutions := signature.class_bindings.len() > 0 ? signature.class_bindings : layout.bindings
        if self.resolve_kind(signature.return_type) != routine.return_type:
            self.substitutions := saved
            return None
        for index in 0..signature.parameter_types.len():
            if self.resolve_kind(signature.parameter_types.get(index)) != routine.parameter_types.get(index + 1):
                self.substitutions := saved
                return None
        let instance = Node('Parameter', 'self', signature.token, [])
        let entry = Signature(routine.name, routine.token, [instance, ...signature.parameters], routine.parameter_types,
                              routine.return_type, signature.body, GenericParameters())
        entry.module_name := routine.module_name
        entry.effects := signature.effects
        return EffectSuspension(entry, operation, request, [], [], [], 0, signature.body, routine.parameter_types, None)

    # A field-chain call first evaluates its receiver, then its argument,
    # then the list receiver of append. A handler can replace either field
    # before resuming. Keep each identity, and re-read the list only when
    # the original method asks for its length.
    fn expose_receiver_appends(self, routine: Signature, commands: list[Node], placeholders: list[string]) -> list[Node]:
        let output: list[Node] = []
        for statement in commands:
            let value = statement
            if statement.kind == 'VariableDeclaration' and statement.children.len() > 0:
                value := statement.children.get(statement.children.len() - 1)
            if value.kind != 'ClassMemberAccess' or value.children.len() != 1 or value.children.get(0).kind != 'ClassMemberAccess':
                output.append(statement)
                continue
            let index = routine.parameter_index(value.value)
            if index < 0:
                output.append(statement)
                continue
            let steps = self.capture_receiver_append(value, routine.parameter_types.get(index), statement, placeholders)
            if steps.len() == 0:
                output.append(statement)
            else:
                for step in steps:
                    output.append(step)
        return output

    fn capture_receiver_append(self, value: Node, parameter: string, statement: Node, placeholders: list[string]) -> list[Node]:
        let path = [value]
        let kind = parameter
        let member = value.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let layout = self.layouts.object_layout(kind)
            if layout is not LoweredClass:
                return []
            let position = layout.field_index(member.value)
            if position < 0:
                return []
            kind := layout.fields.get(position).kind
            path.append(member)
            member := member.children.get(0)
        let owner = self.layouts.object_layout(kind)
        if (owner is not LoweredClass or owner.bindings.len() != 0 or member.kind != 'CallExpression' or
            member.children.len() != 1 or not self.tail_capture_quiet(member.children.get(0)) or self.node_kind(member.children.get(0)) != 'string'):
            return []
        let method = owner.method(member.value)
        let layout = owner.methods.get(member.value)
        if (method is not ClassMethod or method.is_static or layout is not ClassLayout or
            layout.module_name != self.scope or layout.name != owner.source.name):
            return []
        let entry = method.signature
        if (entry.body.len() != 2 or entry.parameter_types != ['string'] or entry.return_type != 'int64' or
            entry.asynchronous or entry.generics.names.len() != 0 or self.has_precondition(entry)):
            return []
        for unit in self.layouts.modules.values():
            let records = unit.analysis.records
            for name, parents in records.class_ancestors:
                if parents.contains(layout.name):
                    let child = records.class_layouts.get(name)
                    if child is ClassLayout and child.methods.contains(member.value):
                        return []
        let mutation = entry.body.get(0)
        let finish = entry.body.get(1)
        if (mutation.kind != 'ClassMemberAccess' or mutation.value != 'self' or mutation.children.len() != 1 or
            finish.kind != 'ReturnStatement' or finish.children.len() != 1):
            return []
        let field = mutation.children.get(0)
        let length = finish.children.get(0)
        if (field.kind != 'ClassMemberAccess' or field.children.len() != 1 or length.kind != 'CallExpression' or length.value != 'len' or
            length.children.len() != 1 or self.signatures.get(qualified(self.scope, 'len')) is Signature):
            return []
        let ref = length.children.get(0)
        let append = field.children.get(0)
        if (ref.kind != 'ClassMemberAccess' or ref.value != 'self' or ref.children.len() != 1 or ref.children.get(0).value != field.value or
            ref.children.get(0).children.len() != 0 or self.node_kind(ref) != 'list[string]' or
            append.kind != 'CallExpression' or append.value != 'append' or append.children.len() != 1):
            return []
        let template = append.children.get(0)
        if template.kind != 'StringTemplate' or template.children.len() == 0:
            return []
        let request = template.children.get(template.children.len() - 1)
        if request.kind != 'PerformExpression' or request.children.len() != 1 or self.node_kind(request) != 'string':
            return []
        for index in 0..(template.children.len() - 1):
            let part = template.children.get(index)
            if part.kind != 'TemplateText' and (part.kind != 'Identifier' or part.value != entry.parameters.get(0).value):
                return []
        let steps: list[Node] = []
        let chain: list[Node] = []
        for index in 0..path.len():
            let part = path.get(path.len() - index - 1)
            chain := [Node(part.kind, part.value, part.token, chain)]
        let receiver = self.stage_binding(Node('EffectWriteInput', '', value.token, chain), kind, steps, placeholders)
        let arg = self.stage_binding(member.children.get(0), 'string', steps, placeholders)
        let read = self.staged_member(Node('ClassMemberAccess', receiver.value, ref.token, ref.children), 'list[string]', placeholders)
        let collection = self.stage_binding(Node('EffectWriteInput', '', ref.token, [read]), 'list[string]', steps, placeholders)
        let answer = self.stage_binding(request, 'string', steps, placeholders)
        let parts: list[Node] = [...template.children]
        parts.set(parts.len() - 1, answer)
        let substituted = self.replace_lambda_parameter(Node(template.kind, template.value, template.token, parts),
                                                       entry.parameters.get(0).value, arg)
        let action = Node(append.kind, append.value, append.token, [substituted])
        steps.append(self.staged_member(Node('ClassMemberAccess', collection.value, member.token, [action]), 'none', placeholders))
        if statement.kind == 'VariableDeclaration':
            let size = Node(length.kind, length.value, length.token, [read])
            let fields: list[Node] = [...statement.children]
            fields.set(fields.len() - 1, Node('EffectWriteInput', '', size.token, [size]))
            steps.append(Node(statement.kind, statement.value, statement.token, fields))
        return steps

    fn staged_append(self, statement: Node, saved: set[string]) -> bool:
        let member = self.effect_list_member(statement, saved, 'append', 1)
        return member is Node and self.suspension_input_call(member.children.get(0))

    # Formatting an object can invoke an effectful to_string. Snapshot
    # earlier fields before dispatch and evaluate later receiver projections
    # only when their own interpolation is reached.
    fn receiver_template_fields(self, original: list[Node], routine: Signature, template: Node, operation: string,
                                placeholders: list[string]) -> list[Node]:
        if routine.parameter_types.len() == 0 or routine.parameters.get(0).value != 'self':
            return original
        let kind = routine.parameter_types.get(0)
        let owner = self.layouts.object_layout(kind)
        if owner is not LoweredClass:
            return original
        let steps: list[Node] = []
        let parts: list[Node] = []
        let dispatches: int64 = 0
        for field in template.children:
            if field.kind == 'TemplateText':
                parts.append(field)
                continue
            if field.value != 'self' or field.kind not in ['Identifier', 'ClassMemberAccess']:
                return original
            let receiver = field
            let concrete = kind
            if field.kind == 'ClassMemberAccess':
                if field.children.len() != 1 or field.children.get(0).kind != 'ClassMemberAccess' or field.children.get(0).children.len() != 0:
                    return original
                let index = owner.field_index(field.children.get(0).value)
                if index < 0:
                    return original
                concrete := owner.fields.get(index).kind
                receiver := self.stage_binding(Node('EffectWriteInput', '', field.token, [field]), concrete, steps, placeholders)
                if concrete == 'string' or self.suspension_value(concrete):
                    parts.append(receiver)
                    continue
            let layout = self.layouts.object_layout(concrete)
            if layout is not LoweredClass or layout.bindings.len() != 0:
                return original
            let implementation = layout.methods.get('to_string')
            let method = layout.method('to_string')
            if (implementation is not ClassLayout or implementation.module_name != self.scope or method is not ClassMethod or
                method.is_static or method.signature.return_type != 'string' or method.signature.body.len() != 1 or
                self.has_precondition(method.signature) or method.signature.asynchronous):
                return original
            for unit in self.layouts.modules.values():
                let records = unit.analysis.records
                for name, parents in records.class_ancestors:
                    if parents.contains(implementation.name):
                        let child = records.class_layouts.get(name)
                        if child is ClassLayout and child.methods.contains('to_string'):
                            return original
            let returned = method.signature.body.get(0)
            if returned.kind != 'ReturnStatement' or returned.children.len() != 1:
                return original
            let written = returned.children.get(0)
            if written.kind != 'StringTemplate':
                return original
            for value in written.children:
                if value.kind == 'TemplateText':
                    parts.append(value)
                    continue
                if (value.kind != 'PerformExpression' or value.children.len() != 2 or self.node_kind(value) != 'string' or
                    self.effect_key(value.children.get(1)) != operation):
                    return original
                let input = value.children.get(0)
                if (input.kind != 'ClassMemberAccess' or input.value != 'self' or input.children.len() != 1 or
                    input.children.get(0).kind != 'ClassMemberAccess' or input.children.get(0).children.len() != 0 or
                    self.node_kind(input) != 'string'):
                    return original
                let read = self.staged_member(Node(input.kind, receiver.value, input.token, input.children), 'string', placeholders)
                let held = self.stage_binding(Node('EffectWriteInput', '', read.token, [read]), 'string', steps, placeholders)
                let request = Node(value.kind, value.value, value.token, [held, value.children.get(1)])
                parts.append(self.stage_binding(request, 'string', steps, placeholders))
                dispatches += 1
        if dispatches == 0:
            return original
        let result = Node(template.kind, template.value, template.token, parts)
        let finish = original.get(0)
        steps.append(Node(finish.kind, finish.value, finish.token, [result]))
        return steps

    # A pure string wrapper depends only on the result. Count pending
    # wrappers at dispatch and consume one owned string at each unwind.
    # A copied frame with cleanup would need a separate discard action.
    fn deferred_template(self, subject: Node, clause: Node, delayed: list[Node]) -> Option[Node]:
        if (subject.kind != 'CallExpression' or clause.children.len() != 4 or
            self.local_or_global(subject.value) is StorageSlot):
            return None
        let binding = clause.children.get(0)
        let returned = clause.children.get(1)
        if (binding.kind != 'VariableDeclaration' or binding.children.len() == 0 or self.node_kind(binding) != 'string' or
            binding.value == '_' or returned.kind != 'ReturnStatement' or returned.children.len() != 1):
            return None
        let resume_value = binding.children.get(binding.children.len() - 1)
        let template = returned.children.get(0)
        if (resume_value.kind != 'ResumeExpression' or resume_value.children.len() != 1 or
            template.kind != 'StringTemplate' or template.children.len() == 0):
            return None
        for part in template.children:
            if part.kind != 'TemplateText' and (part.kind != 'Identifier' or part.value != binding.value):
                return None
        let names = clause.children.get(3)
        let short = Node(names.kind, 'short', names.token, names.children)
        let head = Node(clause.kind, clause.value, clause.token, [resume_value, clause.children.get(2), short])
        if single_shot_clause(head) is None or not self.template_without_cleanup([subject], 0):
            return None
        delayed.append(clause)
        return head

    fn template_without_cleanup(self, nodes: list[Node], depth: int64) -> bool:
        if depth > 6:
            return false
        for node in nodes:
            if node.kind in ['FinallyClause', 'TryStatement', 'HandleExpression', 'AwaitExpression', 'SafeMemberExpression',
                             'ReceiverMember', 'IndexedCall', 'LambdaExpression', 'FunctionDeclaration', 'TryExpression']:
                return false
            if node.kind == 'ClassMemberAccess' and node.children.len() == 1 and node.children.get(0).kind == 'CallExpression':
                # Account for overrides as well as the static method.
                let call = node.children.get(0)
                let found = false
                for layout in self.unit.analysis.records.class_layouts.values():
                    let method = layout.methods.get(call.value)
                    if method is ClassMethod:
                        let signature = method.signature
                        if (layout.module_name != self.scope or signature.asynchronous or signature.body.len() == 0 or
                            signature.parameters.len() != call.children.len() or not self.template_without_cleanup(signature.body, depth + 1)):
                            return false
                        found := true
                if not found or not self.template_without_cleanup(call.children, depth):
                    return false
                continue
            if node.kind == 'CallExpression':
                let reference = self.kinds.get(key(node.kind, node.token, node.value))
                if reference is Annotation and reference.reference_module == '@new':
                    let concrete_layout = self.layouts.object_layout(self.node_kind(node))
                    if concrete_layout is not LoweredClass:
                        return false
                    for owner in concrete_layout.source.order:
                        let base = self.unit.analysis.records.class_layouts.get(owner)
                        if base is not ClassLayout or base.module_name != self.scope:
                            return false
                        for field in base.fields.values():
                            if suspending_default(field.initializer_effects):
                                return false
                        let constructor = base.methods.get('new')
                        if constructor is ClassMethod and user_effects(constructor.signature):
                            return false
                else:
                    let target = self.signatures.get(qualified(self.scope, node.value))
                    if target is Signature:
                        if (target.module_name != self.scope or target.asynchronous or target.body.len() == 0 or
                            target.parameters.len() != node.children.len() or not self.template_without_cleanup(target.body, depth + 1)):
                            return false
                    else if node.value not in ['print', 'any', 'all']:
                        return false
            if not self.template_without_cleanup(node.children, depth):
                return false
        return true

    # Rewriting self to a snapshot name gives the selector a new key.
    # Keep the result annotation until every continuation is emitted.
    fn staged_member(self, member: Node, kind: string, placeholders: list[string]) -> Node:
        let site = key(member.kind, member.token, member.value)
        if self.kinds.get(site) is None:
            self.kinds.set(site, Annotation { kind: member.kind, token: member.token, value: member.value, inferred: kind })
            placeholders.append(site)
        return member

    fn suspension_constructor_input(self, node: Node) -> bool:
        let layout = self.layouts.object_layout(self.node_kind(node))
        if layout is not LoweredClass:
            return false
        for name in layout.source.order:
            let base = self.unit.analysis.records.class_layouts.get(name)
            if base is not ClassLayout:
                return false
            let constructor = base.methods.get('new')
            if constructor is ClassMethod and user_effects(constructor.signature):
                return false
            for field in base.fields.values():
                if suspending_default(field.initializer_effects):
                    return false
        let declared = layout.source.methods.get('new')
        return declared is not ClassMethod or not user_effects(declared.signature)
