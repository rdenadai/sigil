    # Only inline a method when all possible receivers use its definition.
    # Each continuation has a slot of its own for the same retained object.
    fn suspension_method(self, subject: Node, kind: string) -> Option[Signature]:
        if subject.children.len() != 1:
            return None
        let member = subject.children.get(0)
        let slot = self.local_or_global(subject.value)
        if member.kind != 'CallExpression' or slot is not StorageSlot:
            return None
        let layout = self.layouts.object_layout(slot.kind)
        if layout is not LoweredClass or layout.bindings.len() != 0:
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
            signature.return_type != kind or not user_effects(signature) or signature.asynchronous or
            not self.suspension_type(kind) or self.has_precondition(signature)):
            return None
        for argument in member.children:
            if not self.suspension_input_call(argument):
                return None
        let receiver = Node('Parameter', 'self', signature.token, [])
        let routine = Signature(signature.name, signature.token, [receiver, ...signature.parameters],
                                [slot.kind, ...signature.parameter_types], kind, signature.body, signature.generics)
        routine.module_name := self.scope
        routine.effects := signature.effects
        return routine

    fn save_method_frame(self, subject: Node, frame: string, shape: string) -> Result[None, CodegenError]:
        let slot = self.local_or_global(subject.value)
        if slot is not StorageSlot:
            return Err(unsupported(subject))
        let layout = self.layouts.object_layout(slot.kind)
        if layout is not LoweredClass:
            return Err(unsupported(subject))
        let member = subject.children.get(0)
        let method = layout.method(member.value)
        if method is not ClassMethod:
            return Err(unsupported(subject))
        let receiver = self.hold_argument(self.load_slot(slot, slot.kind))
        self.save_suspension_value(frame, shape, 0, receiver)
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
