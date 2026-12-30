    # The source spelling of an uncalled method matters only at the
    # expression that reads it, not later uses of a stored Callable.
    fn method_value_label(self, node: Node, shown: string) -> string:
        if self.method_value_reads.get(purity_site(node)) is string:
            return shown.replace('callable', '<lambda>')
        return shown

    fn method_call_help(self, node: Node, fallback: string = '') -> string:
        let read = self.method_value_reads.get(purity_site(node))
        if read is not string:
            return fallback
        let name = node.kind == 'ClassMemberAccess' ? `{node.value}.{read}` : read
        return ''.join(['Did you mean `', name, '()`?'])

    fn operand_call_help(self, left: Node, right: Node) -> string:
        return self.method_call_help(left, self.method_call_help(right))

    fn class_method_value(self, node: Node, receiver: string, member: Node, binding: int64, owner: ClassLayout,
                          method: ClassMethod, on_class: bool, expected: string = '') -> string:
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
        let kind = self.method_value_type(node, member, method.signature, signature, expected)
        if on_class:
            self.annotate(node, kind, '@static-method-value', owner.name, variant=receiver)
        else:
            self.annotate(member, kind, '@bound-method-value', receiver)
            self.annotate(node, kind, binding_index=binding)
        return kind

    fn protocol_method_value(self, node: Node, receiver: string, member: Node, binding: int64,
                             interface_layout: RecordLayout, method: ClassMethod) -> string:
        # An async method already returns Task[T] in its declared signature.
        # Binding the protocol witness constructs a callable, not a running task.
        if method.is_static or method.signature.generics.names.len() != 0:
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
        let projected = node.kind in ['ReceiverMember', 'SafeMemberExpression']
        if binding < 0 and not projected:
            # A projected collection can be kept when it cannot retain self.
            if not self.can_hold_receiver(receiver):
                return true
            self.skip(member.token)
            return false
        let origin = projected ? node.children.get(0) : Node('Identifier', node.value, node.token, [])
        if self.lambda_capture_problem(origin, []) != '' and self.can_hold_receiver(receiver):
            self.error(node.token, 'E0381',
                       `The method '{member.value}' cannot be a value here: it would remember self, and an object that keeps it would never be freed`,
                       help='Make the value outside of the class, from a variable that has the object')
            return false
        return true

    fn method_value_type(self, node: Node, member: Node, declared: Signature, signature: Signature, expected: string = '') -> string:
        if declared.finish_parameter == 'self':
            let name = member.value
            self.error(member.token, 'E0371', `The method '{name}' ends its object, so it cannot be a value: it could be called twice`,
                       help=''.join(['Call it, `', name, '()`']))
            return ''
        if (member.children.len() > 1 or
            (member.children.len() == 1 and member.children.get(0).kind != 'TypeArguments')):
            let call = signature.parameter_types.len() == 0 ? `{member.value}()` : `{member.value}(...)`
            self.error(member.token, 'E0371', `The method '{member.value}' is not called`,
                       help=''.join(['Did you mean `', call, '`?']))
            return ''
        let parameters = signature.parameter_types.clone()
        parameters.append(signature.return_type)
        let family = declared.pure and signature.effects.len() == 0 ? 'PureCallable' : callable_effect_family('Callable', signature.effects)
        let template = self.records.apply_type(family, parameters)
        let kind = template
        if signature.generics.names.len() != 0 or member.children.len() != 0:
            kind := self.specialized_method_value(member, signature, template, expected)
        if kind != '':
            self.function_references.append(FunctionReference(declared, member.token))
            self.method_value_reads.set(purity_site(node), member.value)
        return kind

    fn specialized_method_value(self, member: Node, signature: Signature, template: string, expected: string) -> string:
        let names = signature.generics.names
        let bindings = signature.class_bindings.clone()
        let arguments: list[string] = []
        if member.children.len() == 0:
            let context = expected
            loop self.records.base(context) == 'Option':
                context := self.records.arguments(context).get(0)
            if self.records.is_callable_kind(context):
                let conflict = self.records.infer(template, context, bindings, bindings)
                if conflict != '':
                    self.error(member.token, 'E0373', conflict)
                    return ''
        else:
            let written = member.children.get(0).children
            if written.len() != names.len():
                self.error(member.token, 'E0372', `Method '{member.value}' expects {names.len()} type argument(s), got {written.len()}`)
                return ''
            for index in 0..written.len():
                let kind = self.annotation(written.get(index))
                if kind == '':
                    return ''
                bindings.set(`${names.get(index)}`, kind)
        for name in names:
            let kind = bindings.get(`${name}`, '')
            if kind == '':
                self.error(member.token, 'E0372', `Cannot infer the type arguments of method '{member.value}'`,
                           help=''.join(['Write them, `', member.value, '[...]`, or give the variable a type']))
                return ''
            if self.records.stores_c_pointer(kind):
                self.error(member.token, 'E0338', `Type argument {name} of '{member.value}' is {kind}; a C pointer cannot be a type argument`,
                           help='Pass the C pointer to a function that is not generic')
                return ''
            arguments.append(kind)
        let failure = self.records.validate_bounds(signature.generics, bindings, self.active_generics, member.token)
        if failure is AnalysisIssue:
            return self.annotation_issue(failure)
        if signature.generics.bounds.len() > 0:
            self.bound_checks.append(BoundUse(signature.generics, bindings, self.active_generics, member.token))
        for kind in signature.type_uses:
            if self.checked_collection(self.records.substitute(kind, bindings), member.token) == '':
                return ''
        for kind in signature.hash_uses:
            if not self.check_hashed_value(self.records.substitute(kind, bindings), member.token):
                return ''
        self.collection_checks.append(CollectionCheck(signature, bindings, signature.type_uses.len(),
                                                       signature.hash_uses.len(), member.token))
        for kind in signature.comparison_uses:
            let compared = self.records.substitute(kind, bindings)
            if not self.supports_comparing_tasks(compared, member.token) or not self.require_equality(compared, member.token):
                return ''
        if not self.check_matrix_sources(signature, bindings, member.token) or not self.check_order_uses(signature, bindings, member.token):
            return ''
        for kind in signature.iteration_uses:
            if not self.check_iteration_element(self.records.substitute(kind, bindings), member.token):
                return ''
        if not self.validate_print_uses(signature, bindings, member.token):
            return ''
        let kind = self.records.substitute(template, bindings)
        if self.capture_types:
            let types: list[string] = []
            for parameter in signature.parameter_types:
                types.append(self.records.substitute(parameter, bindings))
            self.capture_specialized_call(member, [], arguments, types, bindings)
        return kind

    fn builtin_method_value(self, node: Node, receiver: string, member: Node, binding: int64, parts: list[string]) -> string:
        if not self.bound_receiver_available(node, receiver, member, binding):
            return ''
        let kind = self.records.apply_type('Callable', parts)
        self.method_value_reads.set(purity_site(node), member.value)
        self.annotate(member, kind, '@bound-builtin-method-value', receiver)
        self.annotate(node, kind, binding_index=binding)
        return kind

    # A method without a promise can still be passed as a pure value if
    # every concrete implementation preserves the callback contract.
    fn check_bound_callback(self, callback: Annotation) -> None:
        let base = self.records.base(callback.reference_name)
        let visited: set[string] = {}
        for instance in self.class_order:
            if instance.is_abstract or not instance.order.contains(base):
                continue
            let owner = self.find_class_owner(instance, callback.value, method=true)
            if owner is not ClassLayout or owner.module_name != self.module_name:
                self.skip(callback.token)
                return
            if not visited.add(owner.name):
                continue
            let method = owner.methods.get(callback.value)
            if method is not ClassMethod or method.signature.generics.names.len() != 0:
                self.skip(callback.token)
                return
            let projected = self.records.class_as(callback.reference_name, owner.name)
            let types = self.records.class_bindings(projected)
            if types.len() != owner.generics.names.len():
                self.skip(callback.token)
                return
            let failure = prove_local_purity(method.signature, self.module_name, self.exports, self.modules,
                                             owner=owner.name, types=types)
            if failure is PurityFailure:
                if failure.description == '':
                    self.skip(callback.token)
                    return
                let name = `{owner.node.value}.{callback.value}`
                let subject = `This function is not pure: it calls '{name}', which {failure.description}`
                let why = 'A pure function is needed because the type that receives it ends with `& {}`'
                let note = `See line {callback.token.line}; '{name}' {failure.description} at line {failure.token.line}. {why}`
                self.error(callback.token, 'E0393', subject, note=note)
                return
        if visited.len() == 0:
            self.skip(callback.token)
