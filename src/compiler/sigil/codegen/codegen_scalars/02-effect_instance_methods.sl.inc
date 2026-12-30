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
        if (layout is not LoweredClass or layout.source.module_name != self.scope or
            layout.parent_constructor != '' or layout.named_dispatch or self.effectful_fields(layout)):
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
        if supplied != signature.parameters.len() or not user_effects(signature):
            return Err(unsupported(subject))
        let target = clause.children.get(clause.children.len() - 2)
        let operation = self.effect_key(target)
        let prefix: list[Node] = []
        let remainder: list[Node] = []
        let request: Option[Node] = None
        for statement in signature.body:
            if statement.kind != 'AssignmentExpression' or statement.children.len() != 2:
                return Err(unsupported(statement))
            let field = statement.children.get(0)
            if field.kind != 'ClassMemberAccess' or field.value != 'self' or field.children.len() != 1:
                return Err(unsupported(field))
            let value = statement.children.get(1)
            if value.kind == 'PerformExpression' and request is None:
                let reference = value.children.get(value.children.len() - 1)
                if self.effect_key(reference) != operation:
                    return Err(unsupported(reference))
                request := value
            else if not self.suspension_input_call(value):
                return Err(unsupported(value))
            if request is None:
                prefix.append(statement)
            else:
                remainder.append(statement)
        if request is not Node or self.count_effect_requests(signature.body, operation) != 1:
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
        let frame = EffectSuspension(entry, contract, request, [], prefix, [], 0, remainder, entry.parameter_types, None)
        return self.emit_suspension(node, clause, kind, frame, provider=provider)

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
        try self.initialize_fields(instance, layout)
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
