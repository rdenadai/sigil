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
            return
        let member = field.node
        let name = self.static_key(layout, member.value)
        if not field.eager:
            self.report_static_binding(field)
            self.statics.roots.append(StaticRoot { name: name, token: member.token })
            self.statics.context := name
        self.before_instance := true
        let value = member.children.get(member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
        let actual = self.expression_type(value, field.kind)
        self.before_instance := false
        self.statics.context := `class:{layout.name}`
        if actual != '' and not self.can_store(field.kind, actual, value) and not (floating_type(field.kind) and signed_integer_literal(value) is not None):
            self.error(member.token, 'E0300', `Cannot assign {actual} to {field.kind}`)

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
                        self.error(field.node.token, 'E0367', `Static field '{field.qualified_name}' can be used before it is initialized`)
                        reported.add(target)
                    continue
                for item in self.statics.dependencies.get(target, []):
                    if item == root.name and not reported.contains(item):
                        let current = self.statics.fields.get(item)
                        if current is ClassField:
                            self.error(current.node.token, 'E0367', `Static field '{current.qualified_name}' can be used before it is initialized`)
                            reported.add(item)
                    pending.append(item)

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
                    self.static_initializer(layout, storage)
                    continue
                let field = layout.fields.get(member.value)
                if field is ClassField and field.initialized:
                    let value = member.children.get(member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
                    let actual = self.expression_type(value, field.kind)
                    if actual != '' and not self.can_store(field.kind, actual, value) and not (floating_type(field.kind) and signed_integer_literal(value) is not None):
                        self.error(member.token, 'E0300', `Cannot assign {actual} to {field.kind}`)
            else if member.kind == 'ClassMethod':
                let method = layout.methods.get(member.value)
                if method is ClassMethod and not method.is_abstract:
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
        let body = method.signature.body
        if body.len() != 0 and body.get(0).kind == 'CallExpression' and body.get(0).value == 'super':
            self.super_anchor := body.get(0).token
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

    fn check_constructor_initialization(self, token: Token) -> None:
        let missing = self.constructor_missing()
        if missing.len() != 0:
            self.error(token, 'E0367', `Constructor does not initialize field(s): {', '.join(missing)}`)

    fn construct_class(self, node: Node, layout: ClassLayout, expected: string = '', written: Option[Node] = None) -> string:
        self.depend_on_class(layout)
        if layout.is_abstract:
            self.error(node.token, 'E0377', `Cannot construct abstract class '{layout.node.value}'`)
            return ''
        let method = layout.methods.get('new')
        let signature = Signature(node.value, node.token, [], [], layout.self_kind, [], layout.generics)
        signature.class_callable := true
        signature.class_constructor := true
        if method is ClassMethod:
            signature.parameters := method.signature.parameters
            signature.parameter_types := method.signature.parameter_types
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
        let result = self.call_signature(node, signature, hint, explicit_types=written)
        if result != '':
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
        self.annotate(node, result, '@new', layout.name)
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
        let names: set[string] = {}
        let providers: list[string] = []
        let found = false
        for index in 1..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is not ClassLayout:
                continue
            let method = owner.methods.get('new')
            if method is not ClassMethod or (layout.bases.len() > 1 and method.synthetic):
                continue
            found := true
            let signature = self.member_signature(layout.self_kind, owner, method)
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
                let result = self.call_signature(member, self.member_signature(layout.self_kind, owner, method), expected)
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

    fn class_member(self, node: Node, layout: ClassLayout, member: Node, binding: int64, on_class: bool = false, receiver_kind: string = '', expected: string = '') -> string:
        let name = member.value
        let calling = member.kind == 'CallExpression'
        let storage = self.static_owner(layout, name)
        if storage is ClassLayout and member.kind == 'ClassMemberAccess' and member.children.len() == 0:
            if not on_class:
                self.error(member.token, 'E0368', `Static field '{name}' must be used on its class`)
                return ''
            return self.static_access(node, member, storage)
        if on_class and storage is ClassLayout and member.kind == 'ClassMemberAccess':
            self.skip(member.token)
            return ''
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
                    if not self.can_access_class_member(owner, method.public, member, 'method'):
                        return ''
                    if name == 'new':
                        self.error(member.token, 'E0368', `Constructor 'new' must be called on its class`)
                        return ''
                    if method.is_static != on_class:
                        let message = method.is_static ? `Static method '{name}' must be called on its class` : `Method '{name}' must be called on an instance of '{layout.node.value}'`
                        self.error(member.token, 'E0368', message)
                        return ''
                    self.depend_on_class(layout)
                    if self.constructor and node.value == 'self':
                        self.skip(member.token)
                        return ''
                    let receiver = receiver_kind == '' ? layout.self_kind : receiver_kind
                    let root = node
                    loop root.kind == 'ReceiverMember':
                        root := root.children.get(0)
                    let result = self.call_signature(member, self.member_signature(receiver, owner, method), expected,
                                                     obligation_anchor=root.token)
                    self.annotate(member, result, '@method', owner.name, variant=receiver)
                    if on_class:
                        self.annotate(node, result, '@static-receiver', layout.name)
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
                    if self.constructor and node.value == 'self' and not self.initialized_fields.contains(name):
                        self.error(member.token, 'E0367', `Field '{name}' read before constructor initialization`)
                        return ''
                    let kind = self.projected_field(receiver_kind, owner, field)
                    let result = kind
                    if member.children.len() != 0:
                        let part = member.children.get(0)
                        let family = self.records.base(kind)
                        if member.children.len() != 1 or family not in ['list', 'set', 'map', 'array']:
                            self.skip(member.token)
                            return ''
                        if field.constant and mutates_collection(part.value):
                            self.error(member.token, 'E0366', `Cannot mutate constant {family} '{member.value}'`)
                            return ''
                        result := self.value_member(member, kind, part, -1)
                    else:
                        self.annotate(member, kind)
                    self.annotate(node, result, binding_index=binding)
                    return result
        if self.find_class_owner(layout, name, not calling) is not None:
            self.skip(member.token)
            return ''
        self.error(member.token, 'E0362', `Unknown member '{name}' on '{layout.node.value}'`)
        return ''

    fn can_access_class_member(self, owner: ClassLayout, public: bool, member: Node, noun: string) -> bool:
        if public or owner.module_name == self.module_name:
            return true
        self.error(member.token, 'E0368', `Cannot access private {noun} '{member.value}'`)
        return false

    fn static_access(self, node: Node, member: Node, owner: ClassLayout) -> string:
        let field = owner.static_fields.get(member.value)
        if field is not ClassField or not self.can_access_class_member(owner, field.public, member, 'attribute'):
            return ''
        self.statics.depend(self.static_key(owner, member.value))
        self.annotate(node, field.kind, '@static-field', owner.name, variant=member.value)
        return field.kind

    fn static_target(self, node: Node) -> Option[ClassLayout]:
        if node.kind != 'ClassMemberAccess' or node.children.len() != 1 or self.lookup(node.value) >= 0:
            return None
        let path = node.value
        let member = node.children.get(0)
        let layout = self.classes.get(self.records.class_types.get(path, ''))
        loop layout is None and member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            path := `{path}.{member.value}`
            layout := self.classes.get(self.records.class_types.get(path, ''))
            member := member.children.get(0)
        return layout

    fn static_assignment(self, node: Node, target: Node, layout: ClassLayout) -> string:
        let member = target.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            member := member.children.get(0)
        let owner = self.static_owner(layout, member.value)
        if owner is not ClassLayout or member.children.len() != 0:
            let _ = self.class_member(target, layout, member, -1, on_class=true)
            return ''
        let field = owner.static_fields.get(member.value)
        if field is not ClassField:
            return ''
        let kind = self.static_access(target, member, owner)
        if kind == '':
            return ''
        let operator = node.token.kind
        if field.constant:
            let postfix = operator in ['++', '--']
            let detail = postfix ? 'Postfix increment requires mutable target' : `Cannot assign to constant member '{member.value}'`
            self.error(postfix ? node.token : target.token, 'E0366', detail)
            return ''
        if operator == '=':
            self.error(node.token, 'E0367', `Cannot initialize an initialized variable with '='`)
            return ''
        if operator in ['++', '--']:
            if numeric_type(kind):
                return kind
            self.skip(node.token)
            return ''
        let value = node.children.get(1)
        let actual = self.expression_type(value, kind)
        if actual == '':
            return ''
        if operator != ':=' and not (operator in ['+=', '-=', '*='] and numeric_type(kind) and numeric_type(actual)):
            self.skip(node.token)
            return ''
        if not self.can_store(kind, actual, value) and not (floating_type(kind) and signed_integer_literal(value) is not None):
            self.error(node.token, 'E0300', `Cannot assign {actual} to {kind}`)
        return kind

    fn class_assignment(self, node: Node, left: Node, layout: ClassLayout, binding: int64, receiver_kind: string) -> string:
        let member = left.children.get(0)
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
            self.error(left.token, 'E0366', `Cannot assign to constant member '{member.value}'`)
            return ''
        let own = self.constructor and left.value == 'self'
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
        let kind = self.projected_field(receiver_kind, owner, field)
        let value = node.children.get(1)
        let actual = self.expression_type(value, compound ? '' : kind)
        if actual == '':
            return ''
        if compound:
            if not numeric_type(kind) or not numeric_type(actual):
                self.skip(node.token)
                return ''
            let operation = node.token.kind.slice(0, node.token.kind.len() - 1)
            let token = Token { ...node.token, kind: operation, value: operation }
            let result = self.scalar_binary(Node('BinaryExpression', operation, token, node.children), kind, actual)
            if result == '':
                return ''
            if result == 'complex' and kind != 'complex':
                self.error(node.token, 'E0300', `Cannot assign {result} to {kind}`)
                return ''
        else if not self.can_store(kind, actual, value) and not (floating_type(kind) and signed_integer_literal(value) is not None):
            self.error(node.token, 'E0300', `Cannot assign {actual} to {kind}`)
        if own:
            self.initialized_fields.add(member.value)
            self.assigned_fields.add(member.value)
        self.annotate(member, kind)
        self.annotate(left, kind, binding_index=binding)
        return kind

    fn indexed_call(self, node: Node, expected: string) -> string:
        let target = node.children.get(node.children.len() - 1)
        let callee = target.children.get(0)
        let index = target.children.get(1)
        let signature = self.functions.get(callee.value, -1)
        if target.kind != 'IndexExpression' or callee.kind != 'Identifier' or index.kind != 'Identifier' or index.children.len() != 0 or signature < 0 or self.signatures.get(signature).generics.names.len() == 0 or self.lookup(callee.value) >= 0:
            self.skip(node.token)
            return ''
        # A bare bracket name was kept as an index by the parser. The callee
        # symbol tells us that this name belongs to the type namespace.
        let written = Node('TypeAnnotation', index.value, index.token, [])
        let arguments: list[Node] = []
        for position in 0..(node.children.len() - 1):
            arguments.append(node.children.get(position))
        arguments.append(Node('TypeArguments', '', callee.token, [written]))
        return self.call_type(Node('CallExpression', callee.value, callee.token, arguments), expected)

    fn arity_error(self, node: Node, signature: Signature, supplied: int64) -> None:
        let expected = signature.parameters.len()
        let missing: list[string] = []
        if supplied < expected:
            for part in supplied..expected:
                missing.append(`'{signature.parameters.get(part).value}'`)
        let detail = missing.len() == 0 ? '' : `: missing {', '.join(missing)}`
        self.error(node.token, 'E0306', `'{node.value}' expects {expected} arguments, got {supplied}{detail}`)

    fn blocking_input(self, node: Node) -> string:
        if node.children.len() != 0:
            self.error(node.token, 'E0306', 'input expects 0 arguments')
            return ''
        if self.in_async_function():
            self.error(node.token, 'E0374', 'Blocking call in async fn would stop every Task',
                       help='Await io.read_line() from std.files.io instead of calling input()')
            return ''
        if self.checking_default or self.current_class != '' or self.lambda_depth > 0:
            self.skip(node.token)
            return ''
        let current = self.current_signature
        if current is Signature:
            current.blocking := true
        return 'string'

    fn track_blocking_call(self, node: Node, callee: Signature) -> None:
        let current = self.current_signature
        if current is Signature:
            self.blocking_calls.append(BlockingEdge(current, callee, node.token,
                                                      not self.checking_default and self.lambda_depth == 0 and self.current_class == ''))
        else if self.current_class != '':
            self.function_references.append(FunctionReference(callee, node.token))

    fn validate_blocking_calls(self) -> None:
        infer_blocking(self.blocking_calls)
        for signature in self.signatures:
            if signature.generator_element != '' and signature.blocking:
                self.error(signature.token, 'E0328', 'A generator cannot call a function with effects {Blocking}',
                           note='Pulling a value from an Iterator cannot block or perform an effect')
        for call in self.blocking_calls:
            if not call.callee.blocking:
                continue
            if not call.precise:
                self.skip(call.token)
            else if call.caller.asynchronous:
                self.error(call.token, 'E0374', 'Blocking call in async fn would stop every Task',
                           help='The call reads input, uses files, or computes for long. Await io.read_line(), io.read_text() or io.write_text() instead, or do it in a worker')
        for reference in self.function_references:
            if reference.target.blocking:
                self.skip(reference.token)

    fn call_type(self, node: Node, expected_result: string = '') -> string:
        let binding = self.lookup(node.value)
        if binding >= 0 and self.records.is_callable_kind(self.bindings.get(binding).type_name):
            return self.callable_value(node, binding)
        let index = self.functions.get(node.value, -1)
        if node.value == 'super' and self.current_class != '':
            return self.super_constructor(node)
        if (index < 0 and binding < 0 and node.value == 'ptr' and not self.records.named_type(node.value) and
            not self.records.contains(node.value) and self.records.class_types.get(node.value) is None):
            return self.pointer_constructor(node)
        if index < 0 and self.lookup(node.value) < 0:
            if self.records.named_type(node.value):
                let target = match self.records.alias_type(node.value):
                    Ok(kind) => kind
                    Err(issue) => self.annotation_issue(issue)
                if target in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'char', 'string'] and node.children.len() == 1:
                    let operand = node.children.get(0)
                    if operand.kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']:
                        self.skip(node.token)
                        return ''
                    let inferred = self.cast_expression(Node('CastExpression', target.upper(), node.token, [operand]))
                    self.annotate(node, inferred, '@alias-cast', target)
                    return inferred
                self.error(node.token, 'E0364', `'{node.value}' names a type, not a function`)
                return ''
            let layout = self.classes.get(self.records.class_types.get(node.value, ''))
            if layout is ClassLayout:
                return self.construct_class(node, layout, expected_result)
        if index < 0 and self.lookup(node.value) < 0:
            let imported = self.imported_functions.get(node.value)
            if imported is Signature:
                self.track_blocking_call(node, imported)
                let inferred = self.call_signature(node, imported, expected_result)
                self.annotate(node, inferred, imported.module_name, imported.name)
                return inferred
        if index < 0 and (node.value == 'Ok' or node.value == 'Err') and self.lookup(node.value) < 0:
            return self.result_constructor(node, expected_result)
        if index < 0 and binding < 0 and node.value in ['spawn', 'cancel']:
            return self.task_builtin(node)
        if index < 0 and node.value == 'input' and binding < 0:
            return self.blocking_input(node)
        if index < 0 and node.value == 'print' and self.lookup(node.value) < 0:
            return self.print_type(node)
        if index < 0 and node.value == 'range' and binding < 0:
            return self.builtin_range(node)
        if index < 0 and binding < 0 and node.value in ['iter', 'next', 'take', 'skip', 'to_list']:
            for argument in node.children:
                if argument.kind in ['TypeArguments', 'NamedArgument', 'SpreadExpression']:
                    self.skip(argument.token)
                    return ''
            return self.iterator_call(node)
        if index < 0 and binding < 0 and node.value in ['abs', 'min', 'max']:
            return self.numeric_builtin(node)
        if index < 0 and binding < 0 and node.value in ['assert_eq', 'assert_ne']:
            return self.assert_comparison(node)
        if index < 0 and node.value == 'len' and self.module_name != '' and self.lookup(node.value) < 0:
            if node.children.len() == 1:
                let argument = self.expression_type(node.children.get(0))
                if argument == 'string' or argument == 'tuple[]' or self.records.base(argument) in ['list', 'map', 'set', 'tuple', 'tuple...', 'array']:
                    return 'int64'
            self.skip(node.token)
            return ''
        if index < 0 or self.lookup(node.value) >= 0 or node.value == 'main':
            self.skip(node.token)
            return ''
        let signature = self.signatures.get(index)
        self.track_blocking_call(node, signature)
        self.statics.depend(`function:{signature.name}`)
        let inferred = self.call_signature(node, signature, expected_result)
        if self.module_name != '':
            self.annotate(node, inferred, self.module_name, signature.name)
        return inferred

    fn numeric_builtin(self, node: Node) -> string:
        let name = node.value
        let expected: int64 = name == 'abs' ? 1 : 2
        let arguments: list[Node] = []
        let kinds: list[string] = []
        let spread = false
        for argument in node.children:
            if argument.kind == 'NamedArgument':
                self.error(argument.token, 'E0306', `'{name}' takes no named arguments`)
                return ''
            if argument.kind == 'TypeArguments':
                self.skip(argument.token)
                return ''
            if argument.kind == 'SpreadExpression':
                spread := true
                let value = argument.children.get(0)
                if value.kind != 'TupleLiteral':
                    self.skip(argument.token)
                    return ''
                if name == 'abs' and node.children.len() == 1 and value.children.len() != 1:
                    self.error(argument.token, 'E0300', 'abs spread requires a one-element tuple')
                    return ''
                let tuple_kind = self.expression_type(value)
                if tuple_kind == '':
                    return ''
                let parts = self.records.arguments(tuple_kind)
                for index in 0..parts.len():
                    arguments.append(value.children.get(index))
                    kinds.append(parts.get(index))
            else:
                arguments.append(argument)
                kinds.append(self.expression_type(argument))
        if arguments.len() != expected:
            self.error(node.token, 'E0306', `{name} expects {expected} argument(s), got {arguments.len()}`,
                       help=`Provide {expected} arguments`)
            return ''
        if kinds.contains(''):
            return ''
        let left = kinds.get(0)
        if name == 'abs':
            if not numeric_type(left) or left == 'complex':
                self.error(node.token, 'E0307', `abs expects a numeric argument, got {self.records.shown(left)}`)
                return ''
            if spread:
                self.annotate(node, left, '@builtin-spread')
            return left
        let right = kinds.get(1)
        if left != right and numeric_type(left) and numeric_type(right):
            if spread:
                self.skip(node.token)
                return ''
            let lhs = arguments.get(0)
            let rhs = arguments.get(1)
            let common = argument_rank(lhs) <= argument_rank(rhs) ? left : right
            if self.can_place_numeric_literals(common, left, lhs) and self.can_place_numeric_literals(common, right, rhs):
                if not self.place_numeric_literals(common, left, lhs) or not self.place_numeric_literals(common, right, rhs):
                    return ''
                left := common
                right := common
        for kind in [left, right]:
            if not self.records.orderable(kind, self.active_generics):
                let display = self.records.shown(kind)
                let text = `{name} expects values that have an order, got {display}`
                if kind.starts_with('$'):
                    self.error(node.token, 'E0307', text, note=`'{display}' can be a type without an order`,
                               help=`Declare it as [{display}: Comparable]`)
                    return ''
                if self.records.contains(kind) or self.records.enum_type(kind) is not None:
                    self.error(node.token, 'E0307', text, help=''.join(['Write `@derive(Comparable)` before ', '\'', self.records.base(display), '\'']))
                    return ''
                if self.records.contains_class(kind) or self.records.protocol_layout(kind) is not None:
                    self.skip(node.token)
                    return ''
                self.error(node.token, 'E0307', text)
                return ''
        if left != right:
            self.error(node.token, 'E0307', `{name} expects arguments with the same type`)
            return ''
        if spread:
            self.annotate(node, left, '@builtin-spread')
        return left

    fn pointer_constructor(self, node: Node) -> string:
        let parameters = node.children.len()
        if parameters == 0:
            self.skip(node.token)
            return ''
        let arguments = node.children.get(parameters - 1)
        if arguments.kind != 'TypeArguments' or arguments.children.len() != 1:
            self.skip(node.token)
            return ''
        let pointee = self.annotation(arguments.children.get(0))
        if pointee == '':
            return ''
        let kind = self.records.apply_type('ptr', [pointee])
        if parameters > 1:
            let source = node.children.get(0)
            let valid = parameters == 2 and source.kind not in ['NamedArgument', 'SpreadExpression']
            let actual = valid ? self.expression_type(source) : ''
            if not valid or actual != '' and not is_c_pointer(actual):
                self.error(node.token, 'E0354', `{kind}(...) takes no argument, for a null pointer, or one C pointer to convert`)
                return ''
            if actual == '':
                return ''
        self.annotate(node, kind, '@c-pointer-constructor')
        return kind
