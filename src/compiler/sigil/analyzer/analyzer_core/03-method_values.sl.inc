    fn class_method_value(self, node: Node, receiver: string, member: Node, binding: int64, owner: ClassLayout,
                          method: ClassMethod, on_class: bool) -> string:
        let name = member.value
        if not self.can_access_class_member(owner, method.public, member, 'method'):
            return ''
        if method.is_static != on_class:
            let place = method.is_static ? 'its class' : `an instance of '{owner.node.value}'`
            self.error(member.token, 'E0368', `Method '{name}' must be read on {place}`)
            return ''
        if not on_class and not self.bound_receiver_available(node, receiver, member, binding):
            return ''
        self.depend_on_class(owner)
        let signature = self.member_signature(receiver, owner, method)
        let kind = self.method_value_type(node, member, method.signature, signature)
        if on_class:
            self.annotate(node, kind, '@static-method-value', owner.name, variant=receiver)
        else:
            self.annotate(member, kind, '@bound-method-value', receiver)
            self.annotate(node, kind, binding_index=binding)
        return kind

    fn protocol_method_value(self, node: Node, receiver: string, member: Node, binding: int64,
                             interface_layout: RecordLayout, method: ClassMethod) -> string:
        if method.is_static or method.signature.asynchronous:
            self.skip(member.token)
            return ''
        if not self.bound_receiver_available(node, receiver, member, binding):
            return ''
        let signature = self.bound_method_signature(interface_layout, receiver, method, receiver)
        let kind = self.method_value_type(node, member, method.signature, signature)
        self.annotate(member, kind, '@bound-method-value', receiver)
        self.annotate(node, kind, binding_index=binding)
        return kind

    fn bound_receiver_available(self, node: Node, receiver: string, member: Node, binding: int64) -> bool:
        if binding < 0 and node.kind != 'ReceiverMember':
            # A projected member does not carry the original binding yet.
            self.skip(member.token)
            return false
        let origin = node.kind == 'ReceiverMember' ? node.children.get(0) : Node('Identifier', node.value, node.token, [])
        if self.lambda_capture_problem(origin, []) != '' and self.can_hold_receiver(receiver):
            self.error(node.token, 'E0381',
                       `The method '{member.value}' cannot be a value here: it would remember self, and an object that keeps it would never be freed`,
                       help='Make the value outside of the class, from a variable that has the object')
            return false
        return true

    fn method_value_type(self, node: Node, member: Node, declared: Signature, signature: Signature) -> string:
        if declared.finish_parameter == 'self':
            let name = member.value
            self.error(member.token, 'E0371', `The method '{name}' ends its object, so it cannot be a value: it could be called twice`,
                       help=''.join(['Call it, `', name, '()`']))
            return ''
        if declared.generics.names.len() != 0 or declared.effects.len() != 0 or member.children.len() != 0:
            self.skip(member.token)
            return ''
        self.function_references.append(FunctionReference(declared, member.token))
        self.method_value_reads.set(purity_site(node), member.value)
        let parameters = signature.parameter_types.clone()
        parameters.append(signature.return_type)
        return self.records.apply_type('Callable', parameters)
