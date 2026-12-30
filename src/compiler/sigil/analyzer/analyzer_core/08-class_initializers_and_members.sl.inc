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

    fn inherited_signature_note(self, owner: ClassLayout, signature: Signature, replacement: Signature) -> string:
        let renamed: map[string, string] = {}
        if replacement.generics.names.len() == signature.generics.names.len():
            for index in 0..signature.generics.names.len():
                renamed.set(`${signature.generics.names.get(index)}`, `${replacement.generics.names.get(index)}`)
        let arguments: list[string] = []
        for item in signature.parameter_types:
            arguments.append(self.records.shown(self.records.substitute(item, renamed), source_types=true))
        let result = self.records.shown(self.records.substitute(signature.return_type, renamed), source_types=true)
        return `The method of '{owner.node.value}' takes ({', '.join(arguments)}) and returns {result}`

    checking_static_initializer: bool = false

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
        self.checking_static_initializer := true
        self.before_instance := true
        let written = member.children.get(0).kind == 'TypeAnnotation'
        let value = member.children.get(written ? 1 : 0)
        let actual = self.expression_type(value, written ? field.kind : '')
        self.before_instance := false
        self.checking_static_initializer := false
        self.statics.context := `class:{layout.name}`
        if not written and actual != '':
            if self.records.stores_c_pointer(actual):
                self.stored_pointer_error(`Field '{member.value}' of '{layout.node.value}'`, actual, layout.node.token)
            field.kind := actual
            self.annotate(member, actual)
        else if actual != '' and not self.can_store(field.kind, actual, value) and not (floating_type(field.kind) and signed_integer_literal(value) is not None):
            let wanted = self.records.shown(field.kind, source_types=true)
            let given = self.records.shown(actual, source_types=true)
            self.error(member.token, 'E0300', `Cannot assign {given} to {wanted}`, note=`The declaration requires {wanted}`,
                       help=self.place_help(value, actual, field.kind, `Provide a value of type {wanted}`))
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

    fn initializer_members(self, node: Node, uses: list[Node]) -> None:
        if node.kind == 'ClassMemberAccess' and node.value == 'self' and node.children.len() > 0:
            uses.append(node.children.get(0))
        for child in node.children:
            self.initializer_members(child, uses)

    fn check_initializer_methods(self, layout: ClassLayout, field: Node, position: int64) -> bool:
        let pending: list[Node] = []
        self.initializer_members(field, pending)
        if pending.len() == 0:
            return true
        let above: map[string, Node] = {}
        let own: set[string] = {}
        for index in 2..layout.node.children.len():
            let member = layout.node.children.get(index)
            if member.kind in ['ClassAttribute', 'ClassMethod']:
                own.add(member.value)
                if index < position:
                    above.set(member.value, member)
        for member in pending:
            if own.contains(member.value) and not above.contains(member.value) and member.value != 'new':
                self.error(member.token, 'E0362', `Unknown member '{member.value}' on '{layout.node.value}'`)
                return false
        let checked: set[string] = {}
        loop pending.len() > 0:
            let name = (pending.pop() ?? field).value
            let method = above.get(name)
            if checked.contains(name) or method is not Node or method.kind != 'ClassMethod':
                continue
            checked.add(name)
            let used: list[Node] = []
            self.initializer_members(method, used)
            for member in used:
                let later = member.value
                if own.contains(later) and not above.contains(later):
                    self.error(field.token, 'E0367', `Field '{field.value}' calls '{name}', which uses '{later}', declared after the field`,
                               help=`Declare '{later}' above the field, or set the field in the constructor`)
                    return false
                pending.append(member)
        return true

    fn check_static_receiver(self, node: Node) -> bool:
        if node.kind in ['ClassMemberAccess', 'Identifier'] and node.value in ['self', 'super']:
            self.error(node.token, 'E0361', `Undefined variable '{node.value}'`,
                       help='A static method has no object: remove `static`, or take the object as a parameter')
            return false
        for child in node.children:
            if not self.check_static_receiver(child):
                return false
        return true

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
                    if not self.check_initializer_methods(layout, member, index):
                        continue
                    let value = member.children.get(member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
                    let enclosing = self.collecting_effects
                    self.collecting_effects := field.initializer_effects
                    let previous_scope = self.scope
                    self.scope := `{layout.name}.default.{member.value}`
                    self.enter_scope()
                    self.local_names.set('self', self.bindings.len())
                    self.bindings.append(Binding {
                        name: 'self', type_name: layout.self_kind, scope: self.scope,
                        token: member.token, mutable: true, parameter: true
                    })
                    let actual = self.expression_type(value, field.kind)
                    self.leave_scope()
                    self.scope := previous_scope
                    self.collecting_effects := enclosing
                    if actual != '' and not self.can_store(field.kind, actual, value) and not (floating_type(field.kind) and signed_integer_literal(value) is not None):
                        let wanted = self.records.shown(field.kind, source_types=true)
                        let given = self.records.shown(actual, source_types=true)
                        self.error(member.token, 'E0300', `Cannot assign {given} to {wanted}`,
                                   help=self.place_help(value, actual, field.kind, `Provide a value of type {wanted}`))
            else if member.kind == 'ClassMethod':
                let method = layout.methods.get(member.value)
                if method is ClassMethod and method.is_abstract:
                    self.analyze_abstract_contracts(layout, method)
                else if method is ClassMethod:
                    if method.is_static and not self.check_static_receiver(member):
                        continue
                    self.constructor := member.value == 'new'
                    let initial_errors = self.errors.len()
                    if self.constructor:
                        self.start_constructor(layout, method)
                    if self.errors.len() == initial_errors:
                        self.function_body(method.signature, `{layout.node.value}.{member.value}`, not method.is_static)
                        if self.constructor and self.unsupported is None:
                            if self.errors.len() == initial_errors or self.uninitialized_return:
                                self.check_constructor_initialization(member.token)
                    self.constructor := false
                    self.active_generics := layout.generics
        self.current_class := ''
        self.active_generics := self.empty_generics
        self.statics.context := ''

    uninitialized_return: bool = false

    fn start_constructor(self, layout: ClassLayout, method: ClassMethod) -> None:
        self.uninitialized_return := false
        self.initialized_fields := {}
        self.assigned_fields := {}
        self.super_anchor := None
        for statement in method.signature.body:
            if statement.kind == 'ContractClause':
                continue
            if statement.kind == 'CallExpression' and statement.value == 'super':
                self.super_anchor := statement.token
            break
        let checked_parent = false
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
                    if (layout.bases.len() == 1 and checked_parent) or (layout.bases.len() > 1 and parent.synthetic):
                        continue
                    checked_parent := true
                    let before = self.current_signature
                    self.current_signature := method.signature
                    let effects_available = self.require_call_effects(parent.signature.effects, method.node.token)
                    for effects in parent.signature.inherited_defaults:
                        self.note_omission(method.node.token, effects)
                    for param in parent.signature.parameters:
                        if param.children.len() > 1:
                            self.note_omission(method.node.token, self.parameter_effects(parent.signature, param.value))
                    self.current_signature := before
                    if not effects_available:
                        return
                    for param in parent.signature.parameters:
                        if param.children.len() == 1 and owner.fields.get(param.value) is None:
                            self.error(method.node.token, 'E0378', 'Constructor must call super(...) for parent constructor arguments')
                            return

    fn validate_constructor_dispatches(self) -> None:
        let seen: set[string] = {}
        let by_depth: map[int64, list[ClassLayout]] = {}
        let depths: list[int64] = []
        for layout in self.class_order:
            let depth = layout.order.len()
            if not by_depth.contains(depth):
                depths.append(depth)
                by_depth.set(depth, [])
            let group = by_depth.get(depth, [])
            group.append(layout)
        depths.sort()
        for depth in depths:
            for layout in by_depth.get(depth, []):
                let construction = Construction(layout, self.classes, layout.node.token, layout.node.token)
                construction.seen := seen
                for issue in construction.follow():
                    self.errors.append(issue)

    fn check_constructor_initialization(self, token: Token) -> None:
        let missing: list[string] = []
        let layout = self.classes.get(self.current_class)
        if layout is ClassLayout:
            for name, field in layout.fields:
                if not self.assigned_fields.contains(name) and self.records.base(field.kind) != 'Option':
                    missing.append(name)
        if missing.len() != 0:
            self.uninitialized_return := true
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
            signature.effects := method.signature.effects
            signature.default_effects := method.signature.default_effects
            signature.inherited_defaults := method.signature.inherited_defaults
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
        let instance = result
        loop self.records.junction(instance):
            let members = self.records.arguments(instance)
            if members.len() == 0:
                instance := layout.self_kind
                break
            instance := members.get(0)
        if result != '':
            if layout.name == WEAK_TYPE:
                let issue = self.records.type_bound_issue(instance, self.active_generics, (origin ?? node).token)
                if issue is AnalysisIssue:
                    return self.annotation_issue(issue)
            if not self.check_specialized_class_text(instance, (origin ?? node).token):
                return ''
            # The factory initializes one slot per field. A subclass can
            # replace even a blocking initializer with a pure expression.
            let selected: set[string] = {}
            for ancestor in layout.order:
                let owner = self.classes.get(ancestor)
                if owner is ClassLayout:
                    let substitutions = self.records.class_bindings(self.records.class_as(instance, ancestor))
                    # The dynamic receiver can escape as its base immediately.
                    # Check the promise of a generic override at construction.
                    if substitutions.len() > 0 and layout.bases.len() > 0:
                        for name, method in owner.methods:
                            let selected_owner = self.find_class_owner(layout, name, true)
                            if (name != 'new' and method.signature.pure and selected_owner is ClassLayout and selected_owner.name == owner.name and
                                self.find_class_owner(layout, name, true, inherited=true) is ClassLayout):
                                let check = CopyCall(self.current_signature, method.signature, substitutions, (origin ?? node).token)
                                check.overrides_only := true
                                self.copy_calls.append(check)
                    for name in owner.fields.keys():
                        let field = owner.fields.get(name)
                        if field is ClassField:
                            if selected.add(name) and field.initialized:
                                self.note_omission(node.token, field.initializer_effects)
                            let kind = self.records.substitute(field.kind, substitutions)
                            if self.checked_collection(kind, node.token) == '':
                                return ''
        self.annotate(origin ?? node, result, '@new', layout.name, variant=instance == result ? '' : instance)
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
        let defaults: map[string, set[string]] = {}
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
                if param.children.len() > 1:
                    defaults.set(param.value, self.parameter_effects(signature, param.value))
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
        signature.default_effects := defaults
        if parent_signature is Signature:
            signature.body := parent_signature.body
            signature.inherited_defaults := parent_signature.inherited_defaults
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
                    self.error(member.token, 'E0377', `super method '{member.value}' is abstract in '{owner.node.value}'`,
                               help='Call a method that has a body')
                    return ''
                self.track_blocking_call(member, method.signature)
                let precondition = self.method_precondition_signature(layout.self_kind, owner, member.value)
                let result = self.call_signature(member, self.member_signature(layout.self_kind, owner, method), expected,
                                                 obligation_anchor=node.token, inherited_precondition=precondition)
                self.annotate(member, result, '@super', owner.name, variant=layout.self_kind)
                return result
        self.error(member.token, 'E0362', `Unknown super member '{member.value}'`)
        return ''

    # Aliases already have canonical arguments, including private or qualified types.
    # Supply them explicitly so constructor inference cannot change the specialization.
    fn alias_arguments(self, node: Node, kind: string) -> Node:
        let types: list[Node] = []
        for part in self.records.arguments(kind):
            types.append(Node('ResolvedType', part, node.token, []))
        return Node('TypeArguments', '', node.token, types)

    fn class_namespace(self, access: Node, namespace: Node, layout: ClassLayout, expected: string) -> string:
        let member = namespace.children.get(0)
        let written: list[Node] = []
        if namespace.children.len() > 1:
            let arguments = namespace.children.get(1)
            if arguments.kind not in ['TypeArguments', 'SelfArguments'] or namespace.children.len() != 2:
                self.skip(namespace.token)
                return ''
            written := arguments.children
        let arity = layout.generics.names.len()
        if written.len() != arity:
            let message = arity == 0 ? `Class '{namespace.value}' is not generic` : `Class '{namespace.value}' expects {arity} type argument(s), got {written.len()}`
            let parameters = ', '.join(layout.generics.names)
            let access_name = `{namespace.value}[{parameters}].{member.value}`
            let help = arity == 0 or member.kind != 'CallExpression' ? '' : ''.join(['Write `', access_name, '`, with a type in place of ', parameters])
            self.error(namespace.token, 'E0372', message, help=help)
            return ''
        let arguments: list[string] = []
        for item in written:
            if item.kind == 'TypeAnnotation' and item.token.kind == 'IDENTIFIER' and self.lookup(item.value) >= 0 and not self.records.named_type(item.value):
                self.error(item.token, 'E0372', 'Generic type argument must name a type, not a value')
                return ''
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
        if calling:
            self.member_receivers.set(purity_site(member), receiver)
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
        if not on_class and calling and name == 'clone' and self.records.persistent_collection(receiver):
            return self.clone_member(node, receiver, member, binding)
        let fallback = name != member.value
        let storage = self.static_owner(layout, name)
        if storage is ClassLayout and member.kind == 'ClassMemberAccess':
            if not on_class:
                self.error(member.token, 'E0368', `Static field '{name}' must be used on its class`,
                           help=''.join(['Write `', storage.node.value, '.', name, '`']))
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
                    if (name == 'starting_with' and owner.module_name == 'std.data.collections.sorted' and
                        self.module_name != owner.module_name):
                        let keys = self.records.arguments(self.records.class_as(receiver, owner.name))
                        if keys.len() > 0 and refinement_storage(keys.get(0)) != 'string':
                            let key = self.records.shown(keys.get(0), source_types=true)
                            self.error(member.token, 'E0300', `'starting_with' needs keys that are a string, got {key}`)
                            return ''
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
                    if not self.check_derived_use(receiver, owner, method, member.token):
                        return ''
                    if name == 'to_string' and self.records.has_core_method(receiver, name):
                        self.remember_text_evaluation(member, receiver)
                    self.track_blocking_call(member, method.signature)
                    let root = node
                    loop root.kind == 'ReceiverMember':
                        root := root.children.get(0)
                    if on_class and root.kind == 'IndexExpression':
                        root := root.children.get(0)
                    let precondition = self.method_precondition_signature(receiver, owner, name)
                    let signature = self.member_signature(receiver, owner, method)
                    if owner.generics.names.len() > 0 and signature.generics.names.len() == 0:
                        let projected = self.records.class_as(receiver, owner.name)
                        let bindings = self.records.class_bindings(projected)
                        let source = method.signature
                        self.collection_checks.append(CollectionCheck(source, bindings, source.type_uses.len(),
                                                                       source.hash_uses.len(), root.token))
                    let first_call = self.copy_calls.len()
                    let result = self.call_signature(invocation, signature, expected, obligation_anchor=root.token,
                                                     inherited_precondition=precondition, routed_receiver=routed_receiver)
                    if not on_class and signature.generics.names.len() > 0 and result != '':
                        for index in first_call..self.copy_calls.len():
                            let call = self.copy_calls.get(index)
                            if call.target is signature:
                                self.check_override_types(layout, owner, name, call)
                                break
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
                    if (self.records.junction(kind) and member.children.len() > 0 and
                        member.children.get(member.children.len() - 1).kind == 'TypeArguments'):
                        if not self.can_access_class_member(opposite, field.public, member, 'attribute'):
                            return ''
                        if self.constructor and node.value == 'self' and not self.constructor_can_read(node, member):
                            return ''
                        let selected = self.indexed_junction_field(member, kind)
                        self.annotate(node, selected, binding_index=binding)
                        return selected
                    return self.field_called_as_method(member, layout.node.value, kind)
            if not calling and name != 'new':
                let method = opposite.methods.get(name)
                if method is ClassMethod:
                    return self.class_method_value(node, receiver, member, binding, opposite, method, on_class, expected)
            self.skip(member.token)
            return ''
        if not on_class and calling and name == 'clone' and storage is None:
            return self.clone_member(node, receiver, member, binding)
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
