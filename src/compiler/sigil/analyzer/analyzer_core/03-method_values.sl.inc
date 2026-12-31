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
        let call = name.ends_with(')') ? name : `{name}()`
        return ''.join(['Did you mean `', call, '`?'])

    fn operand_call_help(self, left: Node, right: Node) -> string:
        return self.method_call_help(left, self.method_call_help(right))

    # The parameters of a method that the compiler provides for `kind`, when `name` is one.
    fn provided_parameters(self, kind: string, name: string, token: Token) -> Option[list[string]]:
        if kind == '' or kind.starts_with('$') or self.records.junction(kind):
            return None
        let interface_layout = self.records.protocol_layout(kind)
        if interface_layout is RecordLayout:
            # A protocol value has these without declaring them.
            if interface_layout.field(name) is RecordField or interface_layout.methods.get(name) is ClassMethod:
                return None
            if name in ['to_string', 'hash']:
                return []
            if name == 'equals':
                return [kind]
            return None
        let layout = self.classes.get(self.records.base(kind))
        if layout is ClassLayout and (layout.fields.contains(name) or layout.methods.contains(name)):
            return None
        let record_layout = self.records.get(kind)
        if record_layout is RecordLayout and record_layout.field(name) is RecordField:
            return None
        let raw = refinement_storage(kind)
        let family = self.records.base(kind)
        if name == 'to_string' and raw in ['float32', 'float64']:
            return ['int32']
        if text_scalar(raw):
            for count in 0..4:
                let shape = text_method(raw, name, 3 - count, token)
                if shape is Signature and (name != 'join' or kind != 'string'):
                    # An optional parameter is part of the value.
                    if name == 'to_string' and shape.parameter_types.len() == 0:
                        return None
                    return shape.parameter_types
        # Their members have no other path that makes a value of them.
        if name == 'equals' and (raw == 'complex' or self.records.is_callable_kind(kind)):
            return [kind]
        if name == 'to_string' and (raw == 'complex' or family == 'Matrix'):
            return []
        if family == 'Matrix':
            let taken = self.matrix_value_parameters(kind, name)
            if taken is list[string]:
                return taken
        if family in ['list', 'array', 'set', 'map']:
            let types = self.records.arguments(kind)
            let element = types.get(0)
            if family == 'list' and name == 'sort':
                return ['bool']
            if family == 'list' and name == 'search':
                return [element]
            if name == 'append' and family == 'list' or name == 'get' and family == 'map':
                return None
            let value = family == 'map' ? types.get(1) : element
            for count in 0..3:
                let shape = collection_method(family, name, element, value, count, token)
                if shape is Signature:
                    return shape.parameter_types
        # A class has no method of its own for these, so the compiler provides them as for another value.
        if name == 'to_string':
            if layout is not ClassLayout and (self.composite_text_kind(kind) or text_scalar(raw)):
                return None
            return []
        if name in ['hash', 'clone', 'negate']:
            return []
        if name in ['equals', 'compare', 'add', 'subtract', 'multiply', 'divide']:
            if name == 'equals' and self.records.equatable_value(kind) and layout is not ClassLayout:
                return None
            return [kind]
        return None

    # An optional parameter is not part of the value.
    fn matrix_value_parameters(self, kind: string, name: string) -> Option[list[string]]:
        let element = self.records.arguments(kind).get(0)
        let indices = self.records.apply_type('list', ['int64'])
        if name == 'get':
            return [indices]
        if name == 'set':
            return [indices, element]
        if name in ['reshape', 'permute_axes']:
            return [indices]
        if name in ['squeeze', 'expand_dims', 'flip', 'cumsum', 'cumprod', 'sort', 'argsort']:
            return ['int64']
        if name == 'repeat':
            return ['int64', 'int64']
        if name in ['matmul', 'both', 'either', 'searchsorted']:
            return [kind]
        if name == 'clip':
            return [element, element]
        if name == 'pow':
            return [element]
        if name == 'quantile':
            return ['float64']
        if (matrix_is_reduction(name) or matrix_is_elementwise(name) or name in ['rank', 'shape', 'size', 'dtype', 'copy', 'abs', 'transpose', 'negated', 'diagonal',
                'unique', 'nonzero', 'median', 'var', 'std', 'to_list', 'to_flat_list', 'to_rows', 'to_array', 'to_nested']):
            return []
        return None

    # A method that is read without a call is a function that calls it on the object, as in the reference:
    # `x.len` is `match x:` with one arm, `object => lambda => object.len()`.
    # `subject` is the object the method is read on. The match evaluates it once, where it is read.
    fn bind_provided_method(self, node: Node, subject: Node, member: Node, written: string, types: list[string],
                            expected: string) -> string:
        let token = member.token
        let parameters: list[Node] = []
        let arguments: list[Node] = []
        for index in 0..types.len():
            let name = `$value{index}`
            parameters.append(Node('Parameter', name, token, [Node('ResolvedType', types.get(index), token, [])]))
            arguments.append(Node('Identifier', name, token, []))
        let call = Node('CallExpression', member.value, token, arguments)
        let body = Node('ClassMemberAccess', '$object', token, [call])
        let taken = Node('LambdaExpression', '<lambda>', token, [
            Node('Parameters', '', token, parameters), Node('ReturnType', '', token, []), Node('Block', '', token, [body]),
            Node('TypeParameters', '', token, []), Node('EffectList', '', token, []),
        ])
        let label = types.len() == 0 ? written : `{written}(...)`
        node.kind := 'MatchExpression'
        node.value := ''
        node.children := [subject, Node('MatchArm', '', token, [Node('IdentifierPattern', '$object', token, []), taken])]
        let result = self.expression_type(node, expected)
        self.method_value_reads.set(purity_site(node), label)
        return result

    # Whether the compiler provides a method with this name for some kind of value.
    fn provided_method_name(self, name: string, token: Token) -> bool:
        let known = self.provided_names.get(name)
        if known is bool:
            return known
        let element = 'int64'
        let kinds = ['string', 'bytes', element, 'float64', 'complex',
                     self.records.apply_type('list', [element]), self.records.apply_type('array', [element]),
                     self.records.apply_type('set', [element]), self.records.apply_type('map', ['string', element]),
                     self.records.apply_type('Matrix', ['float64'])]
        let found = false
        for kind in kinds:
            if self.provided_parameters(kind, name, token) is list[string]:
                found := true
                break
        self.provided_names.set(name, found)
        return found

    # A method of a value that was analyzed as `kind`, read without a call: `make().len`.
    fn bind_receiver_method(self, node: Node, subject: Node, member: Node, written: string, kind: string,
                            expected: string) -> Option[string]:
        if member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            return None
        let types = self.provided_parameters(kind, member.value, member.token)
        if types is not list[string]:
            return None
        if self.current_class != '' and self.lambda_capture_problem(subject, []) != '' and self.can_hold_receiver(kind):
            self.error(node.token, 'E0381',
                       `The method '{member.value}' cannot be a value here: it would remember self, and an object that keeps it would never be freed`,
                       help='Make the value outside of the class, from a variable that has the object')
            return ''
        self.analyzed_subject := subject
        self.analyzed_kind := kind
        return self.bind_provided_method(node, subject, member, written, types, expected)

    # `h.items.len`: the object is all of the chain before the method. It is analyzed first, to find
    # its type. When the name is not a provided method of that type, the analysis leaves no trace.
    fn chain_method_value(self, node: Node, expected: string) -> Option[string]:
        let links: list[Node] = []
        let current = node
        loop current.children.len() == 1 and current.children.get(0).kind == 'ClassMemberAccess':
            current := current.children.get(0)
            links.append(current)
        if links.len() == 0:
            return None
        if self.uncalled_chain_method(node, links):
            return ''
        if links.len() < 2 or current.children.len() != 0:
            return None
        let member = links.remove(links.len() - 1)
        if not self.provided_method_name(member.value, member.token):
            return None
        let names = [node.value]
        for link in links:
            names.append(link.value)
        names.append(member.value)
        let subject = self.chain_prefix(node, links, links.len())
        let errors = self.errors.len()
        let annotations = self.annotations.len()
        let unsupported = self.unsupported
        let kind = self.expression_type(subject)
        if kind != '' and self.errors.len() == errors:
            let bound = self.bind_receiver_method(node, subject, member, '.'.join(names), kind, expected)
            if bound is string:
                return bound
        self.forget_trial(errors, annotations, unsupported)
        return None

    # `x.hash.a`: a member of a method that is not called.
    fn uncalled_chain_method(self, node: Node, links: list[Node]) -> bool:
        for index in 0..links.len():
            let member = links.get(index)
            if member.children.len() == 0 or (member.children.len() == 1 and member.children.get(0).kind == 'TypeArguments'):
                continue
            if not self.provided_method_name(member.value, member.token):
                continue
            let errors = self.errors.len()
            let annotations = self.annotations.len()
            let unsupported = self.unsupported
            let kind = self.expression_type(self.chain_prefix(node, links, index))
            let found = kind != '' and self.errors.len() == errors
            let types: Option[list[string]] = found ? self.provided_parameters(kind, member.value, member.token) : None
            self.forget_trial(errors, annotations, unsupported)
            if types is list[string]:
                let call = types.len() == 0 ? `{member.value}()` : `{member.value}(...)`
                self.error(member.token, 'E0371', `The method '{member.value}' is not called`,
                           help=''.join(['Did you mean `', call, '`?']))
                return true
        return false

    # A copy of the chain up to the link at `count`, which is not part of it.
    fn chain_prefix(self, node: Node, links: list[Node], count: int64) -> Node:
        if count == 0:
            return Node('Identifier', node.value, node.token, [])
        let children: list[Node] = []
        for index in 0..count:
            let link = links.get(count - 1 - index)
            let copy = Node(link.kind, link.value, link.token, children)
            children := [copy]
        return Node(node.kind, node.value, node.token, children)

    fn forget_trial(self, errors: int64, annotations: int64, unsupported: Option[Token]) -> None:
        self.unsupported := unsupported
        loop self.errors.len() > errors:
            self.errors.remove(self.errors.len() - 1)
        loop self.annotations.len() > annotations:
            self.annotations.remove(self.annotations.len() - 1)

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
        let arguments: list[string] = []
        let kind = self.method_value_type(node, member, method.signature, signature, expected, arguments)
        if self.records.base(kind) == 'Callable':
            self.method_callbacks.set(purity_site(node), MethodCallback(node.token, member, receiver, owner.name, on_class, arguments))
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

    fn method_value_type(self, node: Node, member: Node, declared: Signature, signature: Signature,
                         expected: string = '', arguments: list[string] = []) -> string:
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
            kind := self.specialized_method_value(member, signature, template, expected, arguments)
        if kind != '':
            self.function_references.append(FunctionReference(declared, member.token))
            self.method_value_reads.set(purity_site(node), member.value)
        return kind

    fn specialized_method_value(self, member: Node, signature: Signature, template: string, expected: string,
                                arguments: list[string]) -> string:
        let names = signature.generics.names
        let bindings = signature.class_bindings.clone()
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
        self.method_value_reads.set(purity_site(node), parts.len() > 1 ? `{member.value}(...)` : member.value)
        self.annotate(member, kind, '@bound-builtin-method-value', receiver)
        self.annotate(node, kind, binding_index=binding)
        return kind

    # A method without a promise can still be passed as a pure value if
    # every concrete implementation preserves the callback contract.
    fn check_bound_callback(self, callback: MethodCallback) -> None:
        let base = self.classes.get(self.records.base(callback.receiver))
        if base is not ClassLayout:
            self.skip(callback.token)
            return
        let visited: set[string] = {}
        let name = callback.member.value
        for instance in self.pure_dispatch_targets(base):
            if callback.is_static ? instance.name != base.name : instance.is_abstract:
                continue
            let owner = self.find_class_owner(instance, name, method=true)
            if owner is not ClassLayout:
                self.skip(callback.token)
                return
            if not visited.add(owner.name):
                continue
            let method = owner.methods.get(name)
            let home = owner.module_name == self.module_name ? self.exports : self.modules.get(owner.module_name)
            if method is not ClassMethod or home is not ModuleExports:
                self.skip(callback.token)
                return
            let projected = self.records.class_as(callback.receiver, owner.name)
            let types = self.records.class_bindings(projected)
            let parameters = method.signature.generics.names
            if types.len() != owner.generics.names.len() or parameters.len() != callback.arguments.len():
                self.skip(callback.token)
                return
            # Overrides may rename their parameters. Bind by declaration
            # position after projecting the receiver onto the defining class.
            for index in 0..parameters.len():
                types.set(`${parameters.get(index)}`, callback.arguments.get(index))
            if owner.module_name != self.module_name:
                for actual in types.values():
                    home.layouts.import_type(actual, self.records)
            let failure = prove_method_callback(callback, owner, method, types, self.module_name, self.exports, self.modules)
            if failure is PurityFailure:
                if failure.description == '':
                    self.skip(callback.token)
                    return
                if callback.arguments.len() > 0 and callback.member.children.len() == 0:
                    # Inference takes the complete pure signature from the
                    # destination. The generated lambda itself promised purity.
                    let routine = Signature('<lambda:method>', callback.member.token, [], [], 'none', [], self.empty_generics)
                    self.report_purity(routine, failure, callback.member.token)
                    return
                let why = 'A pure function is needed because the type that receives it ends with `& {}`'
                let path = failure.note == '' ? '' : `; {failure.note}`
                let note = `See line {callback.member.token.line}{path}. {why}`
                self.error(callback.token, 'E0393', `This function is not pure: it {failure.description}`, note=note)
                return
        if visited.len() == 0:
            self.skip(callback.token)
