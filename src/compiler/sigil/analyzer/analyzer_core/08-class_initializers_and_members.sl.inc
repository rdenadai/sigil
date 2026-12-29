    fn static_key(self, owner: ClassLayout, name: string) -> string:
        return `field:{owner.name}.{name}`

    fn depend_on_class(self, layout: ClassLayout) -> None:
        for name in layout.order:
            self.statics.depend(`class:{name}`)

    fn static_owner(self, layout: ClassLayout, name: string) -> Option[ClassLayout]:
        for owner in layout.order:
            let base = self.classes.get(owner)
            if base is ClassLayout and base.static_fields.get(name) is not None:
                return base
        return None

    fn validate_static_names(self, layout: ClassLayout) -> None:
        for index in 2..layout.node.children.len():
            let member = layout.node.children.get(index)
            let field = layout.static_fields.get(member.value)
            for part in 1..layout.order.len():
                let base = self.classes.get(layout.order.get(part))
                if base is ClassLayout and (base.static_fields.get(member.value) is not None or
                        field is ClassField and (base.fields.get(member.value) is not None or base.methods.get(member.value) is not None)):
                    self.error(member.token, 'E0377', `Member '{member.value}' hides a member of '{base.node.value}'`)
                    return

    fn report_static_binding(self, field: ClassField) -> None:
        if self.module_name == '':
            self.bindings.append(Binding { name: field.qualified_name, type_name: field.kind, scope: 'module',
                                           token: field.node.token, mutable: not field.constant })

    fn static_initializer(self, layout: ClassLayout, field: ClassField) -> None:
        if not field.initialized:
            if not field.eager:
                self.report_static_binding(field)
            return
        let member = field.node
        let name = self.static_key(layout, member.value)
        if not field.eager:
            self.statics.roots.append(StaticRoot { name: name, token: member.token })
            self.statics.context := name
        self.before_instance := true
        let written = member.children.get(0).kind == 'TypeAnnotation'
        let value = member.children.get(written ? 1 : 0)
        let actual = self.expression_type(value, written ? field.kind : '')
        self.before_instance := false
        self.statics.context := `class:{layout.name}`
        if not written and actual != '':
            if self.records.stores_c_pointer(actual):
                self.stored_pointer_error(`Field '{member.value}' of '{layout.node.value}'`, actual, layout.node.token)
            field.kind := actual
            self.annotate(member, actual)
        else if actual != '' and not self.can_store(field.kind, actual, value) and not (floating_type(field.kind) and signed_integer_literal(value) is not None):
            self.error(member.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(field.kind)}`)
        if not field.eager:
            self.report_static_binding(field)

    fn validate_static_initialization(self) -> None:
        if self.statics.fields.len() == 0:
            return
        let reported: set[string] = {}
        for root in self.statics.roots:
            let pending = [root.name]
            let visited: set[string] = {}
            loop pending.len() > 0:
                let target = pending.pop() ?? ''
                if visited.contains(target):
                    continue
                visited.add(target)
                let field = self.statics.fields.get(target)
                if target != root.name and field is ClassField:
                    if field.node.token.line >= root.token.line and not reported.contains(target):
                        self.report_early_static_use(field, root.token)
                        reported.add(target)
                    continue
                for item in self.statics.dependencies.get(target, []):
                    if item == root.name and not reported.contains(item):
                        let current = self.statics.fields.get(item)
                        if current is ClassField:
                            self.report_early_static_use(current, root.token)
                            reported.add(item)
                    pending.append(item)

    fn report_early_static_use(self, field: ClassField, statement: Token) -> None:
        self.error(field.node.token, 'E0367', `Static field '{field.qualified_name}' can be used before it is initialized`,
                   note=`The statement on line {statement.line} runs first and can reach it`,
                   help='Declare the class above that statement')

    fn class_body(self, layout: ClassLayout) -> None:
        self.current_class := layout.name
        self.self_kind := layout.self_kind
        self.active_generics := layout.generics
        self.statics.context := `class:{layout.name}`
        for index in 2..layout.node.children.len():
            let member = layout.node.children.get(index)
            if member.kind == 'ClassAttribute':
                let storage = layout.static_fields.get(member.value)
                if storage is ClassField:
                    if not storage.eager or member.children.get(0).kind == 'TypeAnnotation':
                        self.static_initializer(layout, storage)
                    continue
                let field = layout.fields.get(member.value)
                if field is ClassField and field.initialized:
                    let value = member.children.get(member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
                    let actual = self.expression_type(value, field.kind)
                    if actual != '' and not self.can_store(field.kind, actual, value) and not (floating_type(field.kind) and signed_integer_literal(value) is not None):
                        self.error(member.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(field.kind)}`)
            else if member.kind == 'ClassMethod':
                let method = layout.methods.get(member.value)
                if method is ClassMethod and method.is_abstract:
                    self.analyze_abstract_contracts(layout, method)
                else if method is ClassMethod:
                    self.constructor := member.value == 'new'
                    let initial_errors = self.errors.len()
                    if self.constructor:
                        self.start_constructor(layout, method)
                    if self.errors.len() == initial_errors:
                        self.function_body(method.signature, `{layout.node.value}.{member.value}`, not method.is_static)
                        if self.constructor and self.errors.len() == initial_errors and self.unsupported is None:
                            self.check_constructor_initialization(member.token)
                    self.constructor := false
                    self.active_generics := layout.generics
        self.current_class := ''
        self.active_generics := self.empty_generics
        self.statics.context := ''

    fn start_constructor(self, layout: ClassLayout, method: ClassMethod) -> None:
        self.initialized_fields := {}
        self.assigned_fields := {}
        self.super_anchor := None
        for statement in method.signature.body:
            if statement.kind == 'ContractClause':
                continue
            if statement.kind == 'CallExpression' and statement.value == 'super':
                self.super_anchor := statement.token
            break
        for name in layout.order:
            let owner = self.classes.get(name)
            if owner is not ClassLayout:
                continue
            for field_name in owner.fields.keys():
                let field = owner.fields.get(field_name)
                if field is ClassField and (field.initialized or self.records.base(field.kind) == 'Option'):
                    self.initialized_fields.add(field_name)
                    if field.initialized or owner.name != layout.name:
                        self.assigned_fields.add(field_name)
                else if owner.name != layout.name and self.super_anchor is None:
                    self.error(method.node.token, 'E0378', `Constructor must call super(...) for required parent field '{field_name}'`)
                    return
            if owner.name != layout.name and self.super_anchor is None:
                let parent = owner.methods.get('new')
                if parent is ClassMethod:
                    let before = self.current_signature
                    self.current_signature := method.signature
                    let effects_available = self.require_call_effects(parent.signature.effects, method.node.token)
                    self.current_signature := before
                    if not effects_available:
                        return
                    for param in parent.signature.parameters:
                        if param.children.len() == 1 and owner.fields.get(param.value) is None:
                            self.error(method.node.token, 'E0378', 'Constructor must call super(...) for parent constructor arguments')
                            return

    fn constructor_missing(self) -> list[string]:
        let missing: list[string] = []
        let layout = self.classes.get(self.current_class)
        if layout is ClassLayout:
            for name in layout.fields.keys():
                if not self.initialized_fields.contains(name):
                    missing.append(name)
        return missing

    fn constructor_dispatch_ready(self, layout: ClassLayout) -> bool:
        if self.lambda_depth != 0:
            return false
        for name in layout.order:
            let owner = self.classes.get(name)
            if owner is not ClassLayout:
                return false
            for field in owner.fields.keys():
                if not self.initialized_fields.contains(field):
                    return false
        return true

    fn allow_constructor_dispatch(self, token: Token) -> bool:
        let active = self.classes.get(self.current_class)
        if active is not ClassLayout or not self.constructor_dispatch_ready(active):
            self.skip(token)
            return false
        active.constructor_dispatches := true
        return true

    fn validate_constructor_dispatches(self) -> None:
        for layout in self.class_order:
            for index in 1..layout.order.len():
                let base = self.classes.get(layout.order.get(index))
                if base is not ClassLayout or not base.constructor_dispatches:
                    continue
                # A virtual call from a base can reach methods of the concrete class.
                # Its extra fields need defaults until we can prove what those methods read.
                for name in layout.order:
                    if base.order.contains(name):
                        continue
                    let extra = self.classes.get(name)
                    if extra is ClassLayout:
                        for field in extra.fields.values():
                            if not field.initialized and self.records.base(field.kind) != 'Option':
                                self.skip(field.node.token)
                                return

    fn check_constructor_initialization(self, token: Token) -> None:
        let missing: list[string] = []
        let layout = self.classes.get(self.current_class)
        if layout is ClassLayout:
            for name, field in layout.fields:
                if not self.assigned_fields.contains(name) and self.records.base(field.kind) != 'Option':
                    missing.append(name)
        if missing.len() != 0:
            missing.sort()
            self.error(token, 'E0367', `Constructor does not initialize field(s): {', '.join(missing)}`)

    fn constructor_can_read(self, receiver: Node, member: Node) -> bool:
        let name = member.value
        if self.initialized_fields.contains(name):
            return true
        if self.assigned_fields.contains(name):
            # Like the reference construction pass, a loop may leave the field unset.
            let layout = self.classes.get(self.current_class)
            if layout is ClassLayout:
                self.error(receiver.token, 'E0367', `The constructor of '{layout.node.value}' reads field '{name}' before it has a value`,
                           help=`Set '{name}' before this, or give it an initializer`)
                return false
        self.error(member.token, 'E0367', `Field '{name}' read before constructor initialization`)
        return false

    fn construct_priority_queue(self, node: Node, layout: ClassLayout, expected: string, written: Option[Node], origin: Node) -> string:
        let types = written
        if types is None and node.children.len() != 0:
            let last = node.children.get(node.children.len() - 1)
            if last.kind == 'TypeArguments':
                types := last
        let arity = types is Node ? types.children.len() : 0
        if types is not Node or arity != 1:
            self.error(origin.token, 'E0372', `PriorityQueue expects 1 type argument, got {arity}`,
                       help='Write `PriorityQueue[T](...)`, with a type in place of T')
            return ''
        let element = self.annotation(types.children.get(0))
        if element == '':
            return ''
        let ranked = layout.methods.get('ranked')
        if ranked is not ClassMethod:
            self.skip(origin.token)
            return ''
        let receiver = self.records.apply_type(layout.name, [element])
        let invocation = priority_queue_ranked(origin.kind == 'IndexedCall' ? origin : node)
        let signature = self.member_signature(receiver, layout, ranked)
        let kind = self.call_signature(invocation, signature, expected)
        self.annotate(invocation, kind, '@method', layout.name, variant=receiver)
        self.annotate(origin, kind, '@priority-queue', layout.name, variant=receiver)
        return kind

    fn construct_class(self, node: Node, layout: ClassLayout, expected: string = '', written: Option[Node] = None, origin: Option[Node] = None) -> string:
        self.depend_on_class(layout)
        if layout.module_name == 'std.data.collections.queues' and layout.node.value == 'PriorityQueue':
            return self.construct_priority_queue(node, layout, expected, written, origin ?? node)
        if layout.is_abstract:
            self.error(node.token, 'E0377', `Cannot construct abstract class '{layout.node.value}'`)
            return ''
        let method = layout.methods.get('new')
        let signature = Signature(node.value, node.token, [], [], layout.self_kind, [], layout.generics)
        signature.class_callable := true
        signature.class_constructor := true
        if method is ClassMethod:
            self.track_blocking_call(node, method.signature)
            signature.parameters := method.signature.parameters
            signature.parameter_types := method.signature.parameter_types
            signature.body := method.signature.body
            signature.module_name := layout.module_name
            signature.print_uses := method.signature.print_uses
        else:
            for owner_name in layout.order:
                let owner = self.classes.get(owner_name)
                if owner is ClassLayout:
                    for field_name in owner.fields.keys():
                        let field = owner.fields.get(field_name)
                        if field is ClassField and not field.initialized and self.records.base(field.kind) != 'Option':
                            self.error(node.token, 'E0378', `Class '{layout.node.value}' has required fields but no constructor`)
                            return ''
        let hint = expected == '' and layout.name == self.current_class ? layout.self_kind : expected
        let result = self.call_signature(node, signature, hint, explicit_types=written, origin=origin)
        if result != '':
            if layout.name == WEAK_TYPE:
                let issue = self.records.type_bound_issue(result, self.active_generics, (origin ?? node).token)
                if issue is AnalysisIssue:
                    return self.annotation_issue(issue)
            if not self.check_specialized_class_text(result, (origin ?? node).token):
                return ''
            for ancestor in layout.order:
                let owner = self.classes.get(ancestor)
                if owner is ClassLayout:
                    let substitutions = self.records.class_bindings(self.records.class_as(result, ancestor))
                    for name in owner.fields.keys():
                        let field = owner.fields.get(name)
                        if field is ClassField:
                            let checked = self.records.collection_key_issue(self.records.substitute(field.kind, substitutions), node.token)
                            if checked is AnalysisIssue:
                                return self.annotation_issue(checked)
        self.annotate(origin ?? node, result, '@new', layout.name)
        return result

    fn super_constructor(self, node: Node) -> string:
        let layout = self.classes.get(self.current_class)
        if not self.constructor or layout is not ClassLayout or layout.bases.len() == 0:
            self.error(node.token, 'E0371', 'super(...) is only valid inside a derived constructor')
            return ''
        let anchor = self.super_anchor
        if anchor is not Token or anchor.line != node.token.line or anchor.column != node.token.column:
            self.error(node.token, 'E0371', 'super(...) must be the first constructor statement')
            return ''
        let params: list[Node] = []
        let kinds: list[string] = []
        let effects: list[string] = []
        let names: set[string] = {}
        let providers: list[string] = []
        let found = false
        let parent_signature: Option[Signature] = None
        let parent_module = ''
        for index in 1..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is not ClassLayout:
                continue
            let method = owner.methods.get('new')
            if method is not ClassMethod or (layout.bases.len() > 1 and method.synthetic):
                continue
            found := true
            let signature = self.member_signature(layout.self_kind, owner, method)
            for required in signature.effects:
                if not effects.contains(required):
                    effects.append(required)
            for part in 0..signature.parameters.len():
                let param = signature.parameters.get(part)
                if names.contains(param.value):
                    self.error(node.token, 'E0378', `Constructor parameter '{param.value}' collides in MRO`)
                    return ''
                names.add(param.value)
                params.append(param)
                kinds.append(signature.parameter_types.get(part))
                providers.append(owner.name)
            if layout.bases.len() == 1:
                parent_signature := signature
                parent_module := owner.module_name
                break
        if layout.bases.len() == 1 and not found:
            self.error(node.token, 'E0378', 'Parent class has no constructor')
            return ''
        if layout.bases.len() > 1:
            for arg in node.children:
                if arg.kind != 'NamedArgument':
                    self.error(node.token, 'E0363', 'Multiple-inheritance super requires named arguments')
                    return ''
        let signature = Signature('super', node.token, params, kinds, 'none', [], self.empty_generics)
        signature.effects := effects
        if parent_signature is Signature:
            signature.body := parent_signature.body
            signature.module_name := parent_module
            signature.class_constructor := true
        let result = self.call_signature(node, signature, '', parent_call=true,
                                         parent_pool=layout.bases.len() > 1, parent_owners=providers)
        for index in 1..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is ClassLayout:
                for name in owner.fields.keys():
                    self.initialized_fields.add(name)
                    self.assigned_fields.add(name)
        return result

    fn super_method(self, node: Node, expected: string) -> string:
        let layout = self.classes.get(self.current_class)
        let member = node.children.get(0)
        if self.scope == '':
            self.skip(node.token)
            return ''
        if self.lookup('self') < 0:
            self.error(node.token, 'E0361', `Undefined variable 'super'`)
            return ''
        if layout is not ClassLayout or layout.bases.len() == 0:
            self.error(node.token, 'E0371', 'super is only valid inside a derived class')
            return ''
        let owner = self.find_class_owner(layout, member.value, true, inherited=true)
        if owner is ClassLayout and member.kind == 'CallExpression':
            let method = owner.methods.get(member.value)
            if method is ClassMethod:
                if member.value == 'new':
                    self.error(member.token, 'E0368', `Constructor 'new' must be called on its class`)
                    return ''
                if method.is_static:
                    self.error(member.token, 'E0368', `Static method '{member.value}' must be called on its class`)
                    return ''
                if not self.can_access_class_member(owner, method.public, member, 'method'):
                    return ''
                if method.is_abstract:
                    self.error(member.token, 'E0377', `super method '{member.value}' is abstract in '{owner.node.value}'`)
                    return ''
                self.track_blocking_call(member, method.signature)
                let precondition = self.method_precondition_signature(layout.self_kind, owner, member.value)
                let result = self.call_signature(member, self.member_signature(layout.self_kind, owner, method), expected,
                                                 inherited_precondition=precondition)
                self.annotate(member, result, '@super', owner.name, variant=layout.self_kind)
                return result
        self.error(member.token, 'E0362', `Unknown super member '{member.value}'`)
        return ''

    fn class_namespace(self, access: Node, namespace: Node, layout: ClassLayout, expected: string) -> string:
        let member = namespace.children.get(0)
        let written: list[Node] = []
        if namespace.children.len() > 1:
            let arguments = namespace.children.get(1)
            if arguments.kind != 'TypeArguments' or namespace.children.len() != 2:
                self.skip(namespace.token)
                return ''
            written := arguments.children
        let arity = layout.generics.names.len()
        if written.len() != arity:
            let message = arity == 0 ? `Class '{namespace.value}' is not generic` : `Class '{namespace.value}' expects {arity} type argument(s), got {written.len()}`
            self.error(namespace.token, 'E0372', message)
            return ''
        let arguments: list[string] = []
        for item in written:
            let kind = self.annotation(item)
            if kind == '':
                return ''
            arguments.append(kind)
        let receiver = self.records.apply_type(layout.name, arguments)
        let issue = self.records.type_bound_issue(receiver, self.active_generics, namespace.token)
        if issue is AnalysisIssue:
            return self.annotation_issue(issue)
        if member.kind == 'CallExpression' and member.value == 'new' and written.len() != 0:
            if layout.is_abstract:
                self.error(access.token, 'E0377', `Cannot construct abstract class '{layout.node.value}'`)
                return ''
            let result = self.construct_class(member, layout, expected, namespace.children.get(1))
            self.annotate(access, result, '@new', layout.name)
            return result
        return self.class_member(access, layout, member, -1, on_class=true, receiver_kind=receiver, expected=expected)

    fn class_member(self, node: Node, layout: ClassLayout, member: Node, binding: int64, on_class: bool = false, receiver_kind: string = '', expected: string = '', routed_receiver: string = '') -> string:
        let calling = member.kind == 'CallExpression'
        let receiver = receiver_kind == '' ? layout.self_kind : receiver_kind
        let invocation = member
        if not on_class and calling and member.value == 'get':
            let fallback_owner = self.find_class_owner(layout, 'get_or', true)
            if fallback_owner is ClassLayout:
                let owner_module = fallback_owner.module_name
                let standard = (owner_module == 'std.data.collections' or owner_module.starts_with('std.data.collections.')
                    or owner_module == 'std.network.http.wire' or owner_module.starts_with('std.network.http.wire.'))
                if standard:
                    let types = self.records.arguments(receiver)
                    let optional_values = types.len() == 2 and self.records.base(types.get(1)) == 'Option'
                    if member.children.len() == 2 or optional_values and collection_only_key(member):
                        invocation := collection_get_fallback(member)
        let name = invocation.value
        let fallback = name != member.value
        let storage = self.static_owner(layout, name)
        if storage is ClassLayout and member.kind == 'ClassMemberAccess':
            if not on_class:
                self.error(member.token, 'E0368', `Static field '{name}' must be used on its class`)
                return ''
            return self.static_access(node, member, storage)
        if on_class and calling and name == 'new' and layout.methods.get(name) is not None:
            if layout.is_abstract:
                self.error(node.token, 'E0377', `Cannot construct abstract class '{layout.node.value}'`)
                return ''
            let result = self.construct_class(member, layout, expected)
            self.annotate(node, result, '@new', layout.name)
            return result
        let owner = self.find_class_owner(layout, name, calling)
        if owner is ClassLayout:
            if calling:
                let method = owner.methods.get(name)
                if method is ClassMethod:
                    if not fallback and not self.can_access_class_member(owner, method.public, member, 'method'):
                        return ''
                    if name == 'new':
                        self.error(member.token, 'E0368', `Constructor 'new' must be called on its class`)
                        return ''
                    if method.is_static != on_class:
                        let message = method.is_static ? `Static method '{name}' must be called on its class` : `Method '{name}' must be called on an instance of '{layout.node.value}'`
                        self.error(member.token, 'E0368', message)
                        return ''
                    self.depend_on_class(layout)
                    if self.constructor and (node.value == 'self' or self.receiver_aliases.contains(binding)) and not self.allow_constructor_dispatch(member.token):
                        return ''
                    if not self.check_derived_use(receiver, owner, method, member.token):
                        return ''
                    if name == 'to_string' and self.records.has_core_method(receiver, name):
                        self.remember_text_evaluation(member, receiver)
                    self.track_blocking_call(member, method.signature)
                    let root = node
                    loop root.kind == 'ReceiverMember':
                        root := root.children.get(0)
                    let precondition = self.method_precondition_signature(receiver, owner, name)
                    let result = self.call_signature(invocation, self.member_signature(receiver, owner, method), expected,
                                                     obligation_anchor=root.token, inherited_precondition=precondition, routed_receiver=routed_receiver)
                    self.annotate(member, result, fallback ? '@method-fallback' : '@method', owner.name, variant=receiver)
                    if on_class:
                        self.annotate(node, result, '@static-receiver', layout.name, variant=receiver)
                    else:
                        self.annotate(node, result, binding_index=binding)
                    return result
            else:
                let field = owner.fields.get(name)
                if field is ClassField:
                    if not self.can_access_class_member(owner, field.public, member, 'attribute'):
                        return ''
                    if on_class:
                        self.error(member.token, 'E0368', `Field '{name}' must be used on an instance of '{layout.node.value}'`)
                        return ''
                    if self.constructor and node.value == 'self' and not self.constructor_can_read(node, member):
                        return ''
                    let kind = self.projected_field(receiver_kind, owner, field)
                    let result = kind
                    if member.children.len() != 0:
                        let part = member.children.get(0)
                        let family = self.records.base(kind)
                        if member.children.len() != 1:
                            self.skip(member.token)
                            return ''
                        if (field.constant and (family == 'Matrix' and part.value == 'set' or
                            family in ['list', 'set', 'map', 'array'] and mutates_collection(part.value))):
                            self.error(member.token, 'E0366', `Cannot mutate constant {family} '{member.value}'`)
                            return ''
                        result := self.projected_member(member, kind, part, expected)
                    else:
                        self.annotate(member, kind)
                    self.annotate(node, result, binding_index=binding)
                    return result
        let opposite = self.find_class_owner(layout, name, not calling)
        if opposite is ClassLayout:
            if calling and not on_class:
                let field = opposite.fields.get(name)
                if field is ClassField:
                    let kind = self.projected_field(receiver, opposite, field)
                    if self.records.is_callable_kind(kind):
                        if not self.can_access_class_member(opposite, field.public, member, 'attribute'):
                            return ''
                        if self.constructor and node.value == 'self' and not self.constructor_can_read(node, member):
                            return ''
                        let result = self.check_callable_arguments(member, kind)
                        self.annotate(member, result, '@callable-field')
                        self.annotate(node, result, binding_index=binding)
                        return result
            if not calling and name != 'new':
                let method = opposite.methods.get(name)
                if method is ClassMethod:
                    return self.class_method_value(node, receiver, member, binding, opposite, method, on_class, expected)
            self.skip(member.token)
            return ''
        if not on_class and calling and name == 'to_string' and storage is None:
            let receiver = receiver_kind == '' ? layout.self_kind : receiver_kind
            return self.provided_text_member(node, receiver, member, binding)
        if not on_class and calling and name in ['equals', 'hash'] and storage is None:
            let receiver = receiver_kind == '' ? layout.self_kind : receiver_kind
            let inferred = self.equality_member(member, receiver)
            self.annotate(node, inferred, binding_index=binding)
            return inferred
        self.error(member.token, 'E0362', `Unknown member '{name}' on '{layout.node.value}'`)
        return ''

    fn projected_member(self, node: Node, receiver: string, member: Node, expected: string = '') -> string:
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            return self.class_member(node, layout, member, -1, receiver_kind=receiver, expected=expected)
        return self.value_member(node, receiver, member, -1, expected)

    fn can_access_class_member(self, owner: ClassLayout, public: bool, member: Node, noun: string) -> bool:
        if public or owner.module_name == self.module_name:
            return true
        self.error(member.token, 'E0368', `Cannot access private {noun} '{member.value}'`)
        return false

    fn resolve_static_field(self, owner: ClassLayout, member: Node) -> Option[ClassField]:
        let field = owner.static_fields.get(member.value)
        if field is not ClassField or not self.can_access_class_member(owner, field.public, member, 'attribute'):
            return None
        self.statics.depend(self.static_key(owner, member.value))
        return field

    fn static_access(self, node: Node, member: Node, owner: ClassLayout) -> string:
        let field = self.resolve_static_field(owner, member)
        if field is not ClassField:
            return ''
        if member.children.len() == 0:
            self.annotate(node, field.kind, '@static-field', owner.name, variant=member.value)
            return field.kind
        let selector = member.children.get(0)
        let family = self.records.base(field.kind)
        if field.constant and family in ['list', 'set', 'map', 'array'] and selector.kind == 'CallExpression' and mutates_collection(selector.value):
            self.error(selector.token, 'E0366', `Cannot mutate constant {family} '{member.value}'`)
            return ''
        let result = self.projected_member(member, field.kind, selector)
        self.annotate(member, field.kind, '@static-storage', owner.name, variant=member.value)
        self.annotate(node, result, '@static-chain', owner.name, variant=member.value)
        return result

    fn static_target(self, node: Node) -> Option[StaticTarget]:
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1 or self.lookup(node.value) >= 0:
            return None
        let path = node.value
        let member = node.children.get(0)
        let layout = self.classes.get(self.records.class_types.get(path, ''))
        loop layout is None and member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            path := `{path}.{member.value}`
            layout := self.classes.get(self.records.class_types.get(path, ''))
            member := member.children.get(0)
        return layout is ClassLayout ? StaticTarget(layout, member) : None

    fn static_assignment(self, node: Node, target: Node, access: StaticTarget) -> string:
        let member = access.member
        let owner = self.static_owner(access.layout, member.value)
        if owner is not ClassLayout:
            let _ = self.class_member(target, access.layout, member, -1, on_class=true)
            return ''
        let field = self.resolve_static_field(owner, member)
        if field is not ClassField:
            return ''
        let kind = field.kind
        if member.children.len() != 0:
            let result = self.nested_field_assignment(node, target, -1, kind, first=member.children.get(0))
            self.annotate(member, kind, '@static-storage', owner.name, variant=member.value)
            self.annotate(target, result, '@static-target', owner.name, variant=member.value)
            return result
        self.annotate(target, kind, '@static-field', owner.name, variant=member.value)
        let operator = node.token.kind
        if field.constant:
            let postfix = operator in ['++', '--']
            let detail = postfix ? 'Postfix increment requires mutable target' : `Cannot assign to constant member '{member.value}'`
            self.error(postfix ? node.token : target.token, 'E0366', detail)
            return ''
        if operator == '=':
            self.error(node.token, 'E0367', `Cannot initialize an initialized variable with '='`)
            return ''
        return self.field_update_type(node, kind)

    fn nested_field_assignment(self, node: Node, left: Node, binding: int64, receiver_kind: string, first: Option[Node] = None) -> string:
        let receiver = receiver_kind
        let member = first ?? left.children.get(0)
        let own = first is None and self.constructor and left.value == 'self'
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let layout = self.classes.get(self.records.base(receiver))
            if layout is ClassLayout:
                let owner = self.find_class_owner(layout, member.value, false)
                if owner is not ClassLayout:
                    self.skip(member.token)
                    return ''
                let field = owner.fields.get(member.value)
                if field is not ClassField or not self.can_access_class_member(owner, field.public, member, 'attribute'):
                    return ''
                if own and not self.constructor_can_read(left, member):
                    return ''
                receiver := self.projected_field(receiver, owner, field)
            else:
                let record_layout = self.records.get(receiver)
                let field = record_layout is RecordLayout ? record_layout.field(member.value) : None
                if field is not RecordField or record_layout is not RecordLayout:
                    self.skip(member.token)
                    return ''
                receiver := self.records.substitute(field.kind, self.records.bindings(record_layout, receiver))
            self.annotate(member, receiver)
            member := member.children.get(0)
            own := false
        if member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            self.skip(left.token)
            return ''
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            return self.class_assignment(node, left, layout, binding, receiver, projected=member)
        let record_layout = self.records.get(receiver)
        if record_layout is RecordLayout and record_layout.field(member.value) is RecordField:
            self.error(left.token, 'E0366', `Cannot assign to immutable record field '{member.value}'`)
        else:
            self.skip(left.token)
        return ''

    fn class_assignment(self, node: Node, left: Node, layout: ClassLayout, binding: int64, receiver_kind: string,
                        projected: Option[Node] = None) -> string:
        let member = projected ?? left.children.get(0)
        if member.children.len() != 0 and projected is None:
            return self.nested_field_assignment(node, left, binding, receiver_kind)
        if self.static_owner(layout, member.value) is ClassLayout:
            self.error(member.token, 'E0368', `Static field '{member.value}' must be used on its class`)
            return ''
        let owner = self.find_class_owner(layout, member.value, false)
        if owner is not ClassLayout or member.children.len() != 0:
            self.skip(left.token)
            return ''
        let field = owner.fields.get(member.value)
        if field is not ClassField:
            return ''
        if not self.can_access_class_member(owner, field.public, member, 'attribute'):
            return ''
        if field.constant:
            let postfix = node.token.kind in ['++', '--']
            let detail = postfix ? 'Postfix increment requires mutable target' : `Cannot assign to constant member '{member.value}'`
            self.error(postfix ? node.token : left.token, 'E0366', detail)
            return ''
        let own = projected is None and self.constructor and left.value == 'self'
        if own and self.conditional_value_depth > 0:
            self.skip(node.token)
            return ''
        let initialized = not own or self.assigned_fields.contains(member.value)
        if node.token.kind == '=' and initialized:
            self.error(node.token, 'E0367', `Cannot initialize an initialized member with '='`)
            return ''
        if node.token.kind == ':=' and not initialized:
            self.error(node.token, 'E0367', `Cannot reassign an uninitialized member with ':='`)
            return ''
        let compound = node.token.kind not in ['=', ':=']
        if compound and not initialized:
            self.error(node.token, 'E0367', `Cannot apply '{node.token.kind}' to an uninitialized member`)
            return ''
        let kind = self.field_update_type(node, self.projected_field(receiver_kind, owner, field))
        if kind == '':
            return ''
        if own:
            self.initialized_fields.add(member.value)
            self.assigned_fields.add(member.value)
        self.annotate(member, kind)
        if binding < 0:
            return kind
        let declared = self.bindings.get(binding).type_name
        let narrowed = self.narrowed.get(binding, '')
        if projected is Node:
            self.annotate(left, kind, '@field-target', receiver_kind, binding_index=binding, variant=narrowed)
        else if receiver_kind != declared:
            self.annotate(left, kind, '@field-target', receiver_kind, binding_index=binding, variant=receiver_kind)
        else:
            self.annotate(left, kind, binding_index=binding)
        return kind

    fn field_update_type(self, node: Node, kind: string) -> string:
        if node.token.kind in ['++', '--']:
            if numeric_type(kind) or kind == 'byte':
                return kind
            self.error(node.token, 'E0300', 'Postfix increment/decrement requires numeric operand')
            return ''
        let value = node.children.get(1)
        let compound = node.token.kind not in ['=', ':=']
        let actual = self.expression_type(value, compound ? '' : kind)
        if actual == '':
            return ''
        if kind == 'int8' and not self.fits_narrow_literal(kind, value):
            return ''
        if compound:
            let operation = node.token.kind.slice(0, node.token.kind.len() - 1)
            let method = arithmetic_method(operation)
            let provided_operation = method != '' and (self.records.record_arithmetic(kind, method) is Signature or
                                     self.records.has_core_method(kind, method, allow_user_effects=true))
            if not provided_operation and (not numeric_type(kind) or not numeric_type(actual)):
                self.skip(node.token)
                return ''
            let token = Token { ...node.token, kind: operation, value: operation }
            let result = self.scalar_binary(Node('BinaryExpression', operation, token, node.children), kind, actual)
            if result == '':
                return ''
            if result == 'complex' and kind != 'complex' or provided_operation and not self.records.accepts(kind, result):
                self.error(node.token, 'E0300', `Cannot assign {result} to {kind}`)
                return ''
        else if not self.can_store(kind, actual, value) and not (floating_type(kind) and signed_integer_literal(value) is not None):
            self.error(node.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(kind)}`)
        return kind

    fn indexed_call(self, node: Node, expected: string) -> string:
        let target = node.children.get(node.children.len() - 1)
        if target.kind != 'IndexExpression':
            self.skip(node.token)
            return ''
        let callee = target.children.get(0)
        let index = target.children.get(1)
        if callee.kind != 'Identifier' or index.kind != 'Identifier' or index.children.len() != 0:
            self.skip(node.token)
            return ''
        let lexical = self.lookup(callee.value)
        let routine = self.local_functions.get(lexical)
        if lexical >= 0 and routine is not Signature:
            self.skip(node.token)
            return ''
        let index_in_module = lexical >= 0 ? -1 : self.functions.get(callee.value, -1)
        let signature = routine is Signature ? routine :
            index_in_module < 0 ? self.imported_functions.get(callee.value) : self.signatures.get(index_in_module)
        let pointer = lexical < 0 and callee.value == 'ptr' and self.builtin_pointer_name()
        let class_name = signature is None ? self.records.class_types.get(callee.value, '') : ''
        let layout = self.classes.get(class_name)
        if (not pointer and (signature is not Signature or signature.generics.names.len() == 0) and
            (layout is not ClassLayout or layout.generics.names.len() == 0)):
            self.skip(node.token)
            return ''
        # A bare bracket name was kept as an index by the parser. The callee
        # symbol tells us that this name belongs to the type namespace.
        let written = Node('TypeAnnotation', index.value, index.token, [])
        let arguments: list[Node] = []
        for position in 0..(node.children.len() - 1):
            arguments.append(node.children.get(position))
        arguments.append(Node('TypeArguments', '', callee.token, [written]))
        if pointer:
            return self.pointer_constructor(Node('CallExpression', callee.value, node.token, arguments), origin=node)
        let call = Node('CallExpression', callee.value, callee.token, arguments)
        if layout is ClassLayout:
            return self.construct_class(call, layout, expected, origin=node)
        if signature is Signature:
            self.track_blocking_call(node, signature)
            if index_in_module >= 0:
                self.statics.depend(`function:{signature.name}`)
            let inferred = self.call_signature(call, signature, expected, origin=node)
            if routine is Signature:
                self.annotate(node, inferred, '@local-function', binding_index=lexical, variant=self.local_generic_owner)
            else:
                self.annotate(node, inferred, signature.module_name, signature.name)
            return inferred
        return ''
