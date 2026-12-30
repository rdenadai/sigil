    fn function_body(self, signature: Signature, method_scope: string = '', instance: bool = false, clauses_only: bool = false) -> None:
        self.local_names := {}
        # A body may update module integer facts locally, but its declaration
        # does not run it or alter what subsequent declarations can see.
        let outside_numbers = self.known_integers
        self.known_integers := self.copy_integers()
        self.current_signature := signature
        self.narrowed := {}
        self.scope := method_scope == '' ? signature.name : method_scope
        if instance:
            self.local_names.set('self', self.bindings.len())
            self.bindings.append(Binding {
                name: 'self', type_name: self.self_kind, scope: self.scope, token: signature.token, mutable: true, parameter: true
            })
        let layout = self.classes.get(self.current_class)
        self.active_generics := layout is ClassLayout ? self.combined_generics(layout.generics, signature.generics) : signature.generics
        let returned = signature.asynchronous and signature.name != 'main' ? self.records.arguments(signature.return_type).get(0) : signature.return_type
        self.expected_return := signature.generator_element != '' ? self.records.apply_type('Result', ['none', PIPELINE_ERROR_KIND]) : returned
        let initial_errors = self.errors.len()
        let index: int64 = 0
        for param in signature.parameters:
            if self.local_names.get(param.value, -1) >= 0:
                self.error(signature.token, 'E0360', `Parameter '{param.value}' already declared`)
                break
            let kind = signature.parameter_types.get(index)
            if param.children.len() > 1:
                let default = param.children.get(1)
                self.before_instance := self.constructor
                self.checking_default := true
                let actual = self.parameter_default_type(signature, param, default, kind)
                self.checking_default := false
                self.before_instance := false
                if kind == 'int8' and actual != '' and not self.fits_narrow_literal(kind, default):
                    self.error(default.token, 'E0307', `Argument {index + 1} expects {kind}, got {actual}`)
                    break
                if actual != '' and not self.can_store(kind, actual, default):
                    self.error(default.token, 'E0300', `Default for parameter '{param.value}' expects {kind}, got {actual}`)
                    break
            self.local_names.set(param.value, self.bindings.len())
            self.bindings.append(Binding {
                name: param.value, type_name: kind, scope: self.scope, token: param.token, mutable: true, parameter: true
            })
            self.annotate(param, kind, binding_index=self.bindings.len() - 1)
            index += 1
        if self.errors.len() == initial_errors:
            let enclosing = self.collecting_effects
            if signature.name.starts_with('.record.') and signature.name.contains('.field_default.') and signature.inherited_defaults.len() > 0:
                self.collecting_effects := signature.inherited_defaults.get(0)
            let returns = self.statements(signature.body)
            self.collecting_effects := enclosing
            if not clauses_only and not self.constructor and signature.generator_element == '' and signature.name != 'main' and returned != 'none' and not returns and self.errors.len() == initial_errors:
                self.error(signature.token, 'E0369', `Function '{signature.name}' must return {returned} on all paths`)
        self.scope := ''
        self.known_integers := outside_numbers
        self.current_signature := None
        self.active_generics := self.empty_generics
        self.local_names := {}
        self.narrowed := {}

    fn declare_classes(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind != 'ClassDeclaration':
                continue
            if self.records.class_types.get(node.value) is not None or self.imported_name(node.value) or self.effect_catalog.get(node.value) is not None:
                self.error(node.token, 'E0360', `Class '{node.value}' already declared`)
                continue
            let layout = ClassLayout(node, self.record_identity(node.value))
            layout.module_name := self.module_name
            layout.generics := self.generic_names(node.children.get(0), node.token)
            layout.is_abstract := node.children.get(1).value == 'abstract'
            let parameters: list[string] = []
            for parameter in layout.generics.names:
                parameters.append(`${parameter}`)
            layout.self_kind := self.records.apply_type(layout.name, parameters)
            self.records.class_generics.set(layout.name, layout.generics)
            self.records.class_layouts.set(layout.name, layout)
            self.records.class_types.set(node.value, layout.name)
            self.records.class_ancestors.set(layout.name, [])
            self.classes.set(layout.name, layout)
            self.class_order.append(layout)

    fn resolve_class_order(self, layout: ClassLayout) -> None:
        if layout.order.len() != 0 or self.errors.len() != 0 or self.unsupported is not None:
            return
        if layout.resolving:
            self.error(layout.node.token, 'E0377', `Inheritance cycle involving '{layout.node.value}'`)
            return
        layout.resolving := true
        let pending: list[list[string]] = []
        for parent in layout.node.children.get(1).children:
            if parent.value.contains('.') and self.records.class_types.get(parent.value) is None:
                let imported = self.imported_base(parent.value)
                if imported != '':
                    self.records.class_types.set(parent.value, imported)
            let alias = match self.records.alias_type(parent.value):
                Ok(resolved) => resolved
                Err(problem) => self.annotation_issue(problem)
            let name = alias == '' ? self.records.class_types.get(parent.value, '') : self.records.base(alias)
            let base = self.classes.get(name)
            if base is not ClassLayout:
                self.error(layout.node.token, 'E0361', `Unknown base class '{parent.value}'`)
                return
            self.resolve_class_order(base)
            if base.order.len() == 0:
                return
            let supplied = alias == '' ? parent.children.len() : self.records.arguments(alias).len()
            let wanted = base.generics.names.len()
            if supplied != wanted:
                let message = supplied > 0 and wanted == 0 ? `'{parent.value}' is not a generic base` : `Generic base '{parent.value}' expects {wanted} argument(s), got {supplied}`
                self.error(parent.token, 'E0372', message)
                return
            let parsed = self.records.annotation(parent, layout.generics.names)
            let base_type = match parsed:
                Ok(kind) => kind
                Err(problem) => self.annotation_issue(problem)
            if base_type == '':
                return
            let arguments = self.records.arguments(base_type)
            for index in 0..arguments.len():
                let kind = arguments.get(index)
                if self.records.stores_c_pointer(kind):
                    let parameter = base.generics.names.get(index)
                    self.error(parent.token, 'E0338', `Type argument {parameter} of '{parent.value}' is {kind}; a C pointer cannot be a type argument`,
                               help='Pass the C pointer to a function that is not generic')
                    return
            layout.bases.append(base.name)
            layout.base_types.append(base_type)
            pending.append(base.order)
        pending.append(layout.bases)
        let order = merge_class_orders(pending)
        if order is None:
            self.error(layout.node.token, 'E0377', `Inconsistent method resolution order for '{layout.node.value}'`)
            return
        layout.order.append(layout.name)
        for ancestor in order ?? []:
            layout.order.append(ancestor)
        self.records.class_ancestors.set(layout.name, order ?? [])
        self.records.class_bases.set(layout.name, layout.base_types)
        layout.resolving := false

    fn declare_class_members(self, layout: ClassLayout) -> None:
        if layout.order.len() == 0:
            return
        self.current_class := layout.name
        self.self_kind := layout.self_kind
        self.active_generics := layout.generics
        let seen: set[string] = {}
        for index in 2..layout.node.children.len():
            let member = layout.node.children.get(index)
            if member.kind == 'EmptyMember':
                continue
            if member.kind != 'ClassAttribute' and member.kind != 'ClassMethod':
                self.skip(member.token)
                break
            if seen.contains(member.value):
                let current_static = member.kind == 'ClassAttribute' and class_modifier(member, 'STATIC')
                let previous_static = layout.static_fields.get(member.value) is not None
                let same = member.kind == 'ClassAttribute' ? layout.fields.get(member.value) is not None : layout.methods.get(member.value) is not None
                let noun = not same or previous_static or current_static ? 'Member' : member.kind == 'ClassAttribute' ? 'Field' : 'Method'
                let message = current_static and previous_static ? `Variable '{layout.node.value}.{member.value}' already declared in this scope` : `{noun} '{member.value}' already declared`
                self.error(member.token, 'E0360', message)
                break
            seen.add(member.value)
            if member.kind == 'ClassAttribute':
                let written = member.children.get(0)
                let is_static = class_modifier(member, 'STATIC')
                if is_static and layout.generics.names.len() != 0:
                    self.error(member.token, 'E0381', `Generic class '{layout.node.value}' cannot declare the static field '{member.value}'`,
                               help='Declare it in a class without type parameters, or as a variable of the module')
                    break
                let annotated = written.kind == 'TypeAnnotation'
                if not is_static and not annotated and member.children.len() == 1:
                    self.error(member.token, 'E0373', `Class field '{member.value}' requires a type`,
                               help=''.join(['Declare its type, as in `', member.value, ': int32`']))
                    break
                if annotated and self.reject_row_fields(written, 'class'):
                    break
                let kind = annotated ? self.annotation(written) : 'none'
                if kind == '':
                    break
                if self.records.stores_c_pointer(kind):
                    self.stored_pointer_error(`Field '{member.value}' of '{layout.node.value}'`, kind, layout.node.token)
                    break
                let field = ClassField(member, kind, initialized=member.children.len() > int64(annotated ? 2 : 1),
                                       constant=class_modifier(member, 'CONST'), public=class_modifier(member, 'PUB'))
                if is_static:
                    field.qualified_name := `{layout.node.value}.{member.value}`
                    if not field.initialized and self.records.base(kind) != 'Option':
                        self.error(member.token, 'E0367', `Static field '{layout.node.value}.{member.value}' requires an initializer`)
                        break
                    field.eager := ((not annotated or not mentions_array_type(written)) and
                                    (not field.initialized or eager_static_value(member.children.get(annotated ? 1 : 0))))
                    layout.static_fields.set(member.value, field)
                    if not field.eager:
                        self.statics.fields.set(self.static_key(layout, member.value), field)
                else:
                    layout.fields.set(member.value, field)
                if not is_static or annotated:
                    self.annotate(member, kind)
            else:
                self.declare_class_method(layout, member)
        self.current_class := ''
        self.active_generics := self.empty_generics
        layout.ready := self.unsupported is None

    fn combined_generics(self, enclosing: GenericParameters, method_types: GenericParameters) -> GenericParameters:
        if method_types.names.len() == 0:
            return enclosing
        if enclosing.names.len() == 0:
            return method_types
        let combined = GenericParameters()
        for alias in enclosing.aliases.keys():
            combined.aliases.set(alias, enclosing.aliases.get(alias, alias))
        for alias in method_types.aliases.keys():
            combined.aliases.set(alias, method_types.aliases.get(alias, alias))
        for name in enclosing.names:
            if not method_types.names.contains(name):
                combined.names.append(name)
                combined.bounds.set(name, enclosing.bounds.get(name, []))
        for name in method_types.names:
            combined.names.append(name)
            combined.bounds.set(name, method_types.bounds.get(name, []))
        return combined

    fn member_signature(self, receiver: string, owner: ClassLayout, method: ClassMethod, comparison: bool = false) -> Signature:
        let template = method.signature
        let declared = self.records.class_as(receiver, owner.name)
        let bound = self.records.class_bindings(declared)
        if bound.len() == 0:
            return template
        # An ancestor method's own type parameter can have the same
        # spelling as a parameter in the derived receiver. Keep them
        # separate before applying the receiver substitutions. The
        # aliases also protect super calls inside a generic class.
        let names: list[string] = []
        for name in template.generics.names:
            if comparison or declared.contains(`${name}`):
                let fresh = `@method.{names.len()}`
                bound.set(`${name}`, `${fresh}`)
                names.append(fresh)
            else:
                let _ = bound.remove(`${name}`)
                names.append(name)
        let types: list[string] = []
        for kind in template.parameter_types:
            types.append(self.records.substitute(kind, bound))
        let method_types = GenericParameters()
        for name in template.generics.names:
            let alias = names.get(method_types.names.len())
            method_types.names.append(alias)
            let bounds: list[string] = []
            for limit in template.generics.bounds.get(name, []):
                bounds.append(self.records.substitute(limit, bound))
            if bounds.len() != 0:
                method_types.bounds.set(alias, bounds)
        let signature = Signature(template.name, template.token, template.parameters, types,
                                  self.records.substitute(template.return_type, bound), template.body, method_types)
        signature.class_callable := true
        signature.module_name := owner.module_name
        # Keep the underlying lists so a forward call sees copies discovered
        # when the generic class body is visited later.
        signature.tuple_copies := template.tuple_copies
        signature.stored_fields := template.stored_fields
        signature.pure_methods := template.pure_methods
        signature.class_bindings := bound
        signature.class_instantiation := receiver
        signature.asynchronous := template.asynchronous
        signature.generator_element := self.records.substitute(template.generator_element, bound)
        signature.effects := template.effects
        signature.default_effects := template.default_effects
        signature.inherited_defaults := template.inherited_defaults
        for kind in template.print_uses:
            signature.print_uses.append(self.records.substitute(kind, bound))
        for kind in template.text_casts:
            signature.text_casts.append(self.records.substitute(kind, bound))
        for kind in template.text_members:
            signature.text_members.append(self.records.substitute(kind, bound))
        for kind in template.type_uses:
            signature.type_uses.append(self.records.substitute(kind, bound))
        for kind in template.hash_uses:
            signature.hash_uses.append(self.records.substitute(kind, bound))
        signature.finish_parameter := template.finish_parameter
        signature.pure := template.pure
        return signature

    fn finishing_operator(self, name: string, arguments: list[string], returns: string, receiver: string) -> string:
        if name == 'to_string' and returns == 'string' and arguments.len() == 0:
            return 'print(x)'
        if name == 'contains' and returns == 'bool' and arguments.len() == 1:
            return 'x in values'
        if name == 'hash' and returns == 'int64' and arguments.len() == 0:
            return 'hash(x)'
        if returns == receiver and arguments.len() == 0:
            return name == 'negate' ? '-a' : name == 'clone' ? 'clone(x)' : ''
        if arguments != [receiver]:
            return ''
        if name == 'equals' and returns == 'bool':
            return 'a == b'
        if name == 'compare' and returns == 'int32':
            return 'a < b'
        if returns != receiver:
            return ''
        return match name:
            'add' => 'a + b'
            'subtract' => 'a - b'
            'multiply' => 'a * b'
            'divide' => 'a / b'
            _ => ''

    fn check_finishing_operator(self, member: Node, kinds: list[string], result: string, receiver: string) -> bool:
        let operator = self.finishing_operator(member.value, kinds, result, receiver)
        if operator == '':
            return true
        self.error(member.token, 'E0411', ''.join([`'{member.value}' cannot have @finishes, because `, '`', operator, '` calls it']),
                   help='Remove @finishes, or give the method another name')
        return false

    fn declare_class_method(self, layout: ClassLayout, member: Node) -> None:
        let fn_node = member.children.get(1)
        let header = fn_node.children
        if header.len() == 0 or header.get(0).kind != 'Parameters':
            # An undecorated routine with no parameters or type clauses carries its body directly.
            let anchor = fn_node.token
            header := [Node('Parameters', '++', anchor, []), Node('ReturnType', '', anchor, []),
                       Node('Block', '', anchor, fn_node.children), Node('TypeParameters', '', anchor, []),
                       Node('EffectList', '', anchor, [])]
        let params = header.get(0)
        let static_method = class_modifier(member, 'STATIC')
        let effects = header.get(4)
        let asynchronous = params.value.starts_with('async+')
        let constructor = member.value == 'new'
        if asynchronous and effects.children.len() != 0:
            self.error(member.token, 'E0374', 'async functions cannot declare effects',
                       help='Handle the effects inside the async function body')
            return
        if constructor and asynchronous:
            self.error(member.token, 'E0374', `Constructor 'new' cannot be async`)
            return
        let pure = params.value in ['+pure+', 'async+pure+'] or effects.value == 'explicit' and effects.children.len() == 0
        if params.value not in ['++', '+pure+', 'async++', 'async+pure+'] or pure and effects.children.len() != 0:
            self.skip(member.token)
            return
        let required = self.declared_effects(effects)
        if required is not list[string]:
            return
        let method_types = self.generic_names(header.get(3), member.token)
        if constructor and method_types.names.len() != 0:
            self.skip(member.token)
            return
        self.shadow_generic_names(layout.generics, method_types)
        let generics = self.combined_generics(layout.generics, method_types)
        self.function_row_bounds(header.get(3), params, header.get(1), generics)
        self.set_generic_bounds(header.get(3), member.token, generics, routine=true)
        if layout.generics.names.len() > 0:
            for name in method_types.names:
                if generics.bounds.contains(name):
                    method_types.bounds.set(name, generics.bounds.get(name, []))
        if constructor and static_method:
            self.error(member.token, 'E0378', `Constructor 'new' cannot be static`)
            return
        let parameters: list[Node] = []
        let kinds: list[string] = []
        let explicit_self = false
        for parameter in params.children:
            if parameter.value == 'self' and not static_method and parameters.len() == 0 and not explicit_self:
                explicit_self := true
                continue
            let kind = self.annotation(self.rewrite_signature_row(parameter.children.get(0), generics), generics)
            if kind == '':
                return
            parameters.append(parameter)
            kinds.append(kind)
        let returns = header.get(1).children
        let result = returns.len() == 0 ? (constructor ? layout.self_kind : 'none') : self.annotation(self.rewrite_signature_row(returns.get(0), generics), generics)
        if result == '':
            return
        if constructor and result != layout.self_kind and result != 'none':
            self.error(member.token, 'E0378', `Constructor 'new' must return its class type`)
            return
        let body = header.get(2).children
        let executable: int64 = 0
        loop executable < body.len() and body.get(executable).kind == 'ContractClause':
            executable += 1
        let abstract_body = false
        if body.len() - executable == 1:
            let only = body.get(executable)
            abstract_body := only.kind == 'EllipsisLiteral' or only.kind == 'Identifier' and only.value == 'pass' or only.kind == 'ReturnStatement' and only.children.len() == 0
        if abstract_body:
            if not layout.is_abstract:
                self.error(member.token, 'E0377', 'Bodyless methods are only valid in abstract classes')
                return
            if constructor or static_method:
                self.error(member.token, constructor ? 'E0378' : 'E0377',
                           constructor ? `Constructor 'new' cannot be abstract` : 'Abstract methods cannot be static')
                return
        for part in body:
            if part.kind == 'ContractClause':
                if part.value == 'decreases':
                    self.error(part.token, 'E0400', 'A method takes no `decreases`',
                               help='Move the recursion to a function at the top of the file, and call it here')
                    return
                if constructor and part.value == 'ensures':
                    self.error(part.token, 'E0400', 'A constructor takes only `requires`: a class has no invariant',
                               help='Use a record with an `invariant`, or a function that builds the object and has the `ensures`')
                    return
                if (part.value not in ['requires', 'ensures'] or
                    asynchronous and part.value == 'requires' or part.value == 'ensures' and method_types.names.len() != 0):
                    self.skip(part.token)
                    return
        let finishing = member.children.len() > 2 and member.children.get(2).kind == 'FinishingReceiver'
        if finishing and not self.check_finishing_operator(member, kinds, result, layout.self_kind):
            return
        let generated = first_yield(body)
        let element = ''
        if generated is Node:
            if asynchronous:
                self.error(generated.token, 'E0326', 'yield is not allowed in an async function')
                return
            if constructor or self.records.base(result) != 'Iterator':
                self.error(generated.token, 'E0326', `A function containing yield must return Iterator[T], not {self.records.shown(result)}`,
                           help='Declare the return type as Iterator[T]')
                return
            if required.len() > 0:
                self.error(member.token, 'E0328', 'A generator cannot declare effects',
                           note='Pulling a value from an Iterator cannot perform an effect')
                return
            element := self.records.arguments(result).get(0)
            if element == 'none':
                self.error(member.token, 'E0326', 'A generator cannot produce None values')
                return
        let output = asynchronous ? self.records.apply_type('Task', [result]) : constructor ? layout.self_kind : result
        let signature = Signature(member.value, member.token, parameters, kinds, output, body, method_types)
        signature.module_name := layout.module_name
        signature.asynchronous := asynchronous
        signature.generator_element := element
        signature.finish_parameter := finishing ? 'self' : ''
        signature.class_callable := true
        signature.pure := pure
        signature.effects := required
        signature.blocking := required.contains('Blocking')
        let method = ClassMethod(member, signature, is_static=static_method, public=class_modifier(member, 'PUB'),
                                 explicit_self=explicit_self)
        method.is_abstract := abstract_body
        layout.methods.set(member.value, method)

    fn find_class_owner(self, layout: ClassLayout, name: string, method: bool, inherited: bool = false) -> Option[ClassLayout]:
        for index in (inherited ? 1 : 0)..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is ClassLayout:
                if method and owner.methods.get(name) is not None or not method and owner.fields.get(name) is not None:
                    return owner
        return None

    fn inherit_constructor(self, layout: ClassLayout) -> None:
        if layout.constructors_ready or not layout.ready:
            return
        layout.constructors_ready := true
        for index in 1..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is ClassLayout:
                self.inherit_constructor(owner)
        if layout.methods.get('new') is not None:
            return
        # A constructor on one base cannot initialize an unrelated base's fields.
        let seen: set[string] = {}
        for owner_name in layout.order:
            let owner = self.classes.get(owner_name)
            if owner is not ClassLayout:
                continue
            for name in owner.fields.keys():
                if seen.contains(name):
                    continue
                seen.add(name)
                let field = owner.fields.get(name)
                if owner.methods.get('new') is None and field is ClassField and not field.initialized and self.records.base(field.kind) != 'Option':
                    return
        let forwarded: list[Signature] = []
        let params: list[Node] = []
        let kinds: list[string] = []
        let effects: list[string] = []
        let names: map[string, string] = {}
        let repeated: list[string] = []
        let public = true
        let inherited = false
        let omitted: list[set[string]] = []
        for index in 1..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is not ClassLayout:
                continue
            let method = owner.methods.get('new')
            if method is not ClassMethod or (layout.bases.len() > 1 and method.synthetic):
                continue
            inherited := true
            forwarded.append(method.signature)
            public := public and method.public
            for requirement in method.signature.inherited_defaults:
                omitted.append(requirement)
            let signature = self.member_signature(layout.self_kind, owner, method)
            for required in signature.effects:
                if not effects.contains(required):
                    effects.append(required)
            for part in 0..signature.parameters.len():
                let param = signature.parameters.get(part)
                let previous = names.get(param.value)
                if previous is string:
                    repeated := [previous, owner.node.value, param.value]
                names.set(param.value, owner.node.value)
                if param.children.len() == 1:
                    params.append(param)
                    kinds.append(signature.parameter_types.get(part))
                else:
                    omitted.append(self.parameter_effects(signature, param.value))
            if layout.bases.len() == 1:
                break
        if repeated.len() != 0 and params.len() != 0:
            self.error(layout.node.token, 'E0378', `Class '{layout.node.value}' cannot combine the constructors of '{repeated.get(0)}' and '{repeated.get(1)}': both take '{repeated.get(2)}'`,
                       help='Give the parameters different names, so that a value reaches one constructor')
            return
        if inherited:
            let signature = Signature('new', layout.node.token, params, kinds, layout.self_kind, [], self.empty_generics)
            signature.inherited_defaults := omitted
            signature.effects := effects
            let method = ClassMethod(layout.node, signature, false, public, false)
            method.synthetic := true
            for parent in forwarded:
                self.blocking_calls.append(BlockingEdge(signature, parent, layout.node.token, true))
            layout.methods.set('new', method)

    fn validate_class(self, layout: ClassLayout) -> None:
        if not layout.ready:
            return
        let parents = layout.node.children.get(1).children
        for index in 0..layout.base_types.len():
            let parent_type = layout.base_types.get(index)
            let parent = self.classes.get(self.records.base(parent_type))
            if parent is ClassLayout and parent.generics.bounds.len() != 0:
                let arguments = self.records.class_bindings(parent_type)
                for name, bounds in parent.generics.bounds:
                    let concrete = arguments.get(`${name}`, '')
                    if self.classes.get(concrete) is not ClassLayout:
                        continue
                    for requirement in bounds:
                        let bound = self.records.substitute(requirement, arguments)
                        let required = self.records.protocol_layout(bound)
                        if required is RecordLayout:
                            for method in required.methods.values():
                                if method.signature.pure and not method.is_static:
                                    self.pure_protocol_placements.append(ProtocolPlacement(concrete, bound, layout.generics, parents.get(index).token))
                                    break
            let issue = self.records.type_bound_issue(parent_type, layout.generics, parents.get(index).token)
            if issue is AnalysisIssue:
                let _ = self.annotation_issue(issue)
                return
        for name in layout.methods.keys():
            if name == 'new':
                continue
            let own = layout.methods.get(name)
            if own is not ClassMethod:
                continue
            let overrides = false
            for index in 1..layout.order.len():
                let ancestor = self.classes.get(layout.order.get(index))
                if ancestor is not ClassLayout:
                    continue
                let previous = ancestor.methods.get(name)
                if previous is not ClassMethod:
                    continue
                overrides := true
                if own.is_static != previous.is_static:
                    self.error(own.node.token, 'E0377', `Override '{name}' changes static dispatch`)
                    return
                if self.adds_method_effects(own.signature, previous.signature):
                    self.error(own.node.token, 'E0375', `Override '{name}' adds effects to base method`)
                    return
                let copied = (name == 'clone' and own.signature.return_type == layout.self_kind and
                             own.signature.parameters.len() == 0 and own.signature.generics.names.len() == 0 and
                             own.signature.effects.len() == 0 and self.records.has_core_method(ancestor.self_kind, 'clone'))
                let inherited = self.member_signature(layout.self_kind, ancestor, previous, comparison=true)
                if not copied and not self.same_class_signature(own.signature, inherited):
                    self.invalid_overrides += 1
                    self.error(own.node.token, 'E0377', `Override '{name}' has incompatible signature`,
                               note=self.inherited_signature_note(ancestor, inherited, own.signature))
                    return
            if class_modifier(own.node, 'OVERRIDE') != overrides:
                let message = overrides ? `Method '{name}' overrides an inherited method and requires 'override'` : `'override' is only valid on a method that overrides an inherited method; '{name}' does not`
                self.error(own.node.token, 'E0377', message)
                return
        if not self.consistent_class_bases(layout):
            return
        self.validate_virtual_preconditions(layout)
        self.validate_inherited_postconditions(layout)
        self.validate_static_names(layout)
        self.validate_inherited_members(layout)
        let constructor = layout.methods.get('new')
        for name in layout.fields.keys():
            let field = layout.fields.get(name)
            if field is not ClassField:
                continue
            let inherited = self.find_class_owner(layout, name, false, inherited=true)
            if inherited is ClassLayout:
                let existing = inherited.fields.get(name)
                if existing is ClassField and self.projected_field(layout.self_kind, inherited, existing) != field.kind:
                    self.error(field.node.token, 'E0377', `Class field '{name}' changes inherited field type`)
                    return
            if field.initialized or self.records.base(field.kind) == 'Option' or constructor is not ClassMethod or constructor.synthetic:
                continue
            let found = false
            let signature = constructor.signature
            for index in 0..signature.parameters.len():
                if signature.parameters.get(index).value == name:
                    found := true
                    let kind = signature.parameter_types.get(index)
                    if not self.records.same_extent_type(kind, field.kind):
                        self.error(constructor.node.token, 'E0300', `Constructor parameter '{name}' expects {field.kind}, got {kind}`)
                        return
            if not found:
                self.error(constructor.node.token, 'E0378', `Constructor 'new' requires parameter '{name}'`)
                return

    fn consistent_class_bases(self, layout: ClassLayout) -> bool:
        let specializations: map[string, string] = {}
        for name in layout.order:
            let owner = self.classes.get(name)
            if owner is not ClassLayout:
                continue
            let as_owner = self.records.class_as(layout.self_kind, name)
            let bindings = self.records.class_bindings(as_owner)
            for parent in owner.base_types:
                let actual = self.records.substitute(parent, bindings)
                let family = self.records.base(actual)
                let prior = specializations.get(family)
                if prior is string and prior != actual:
                    let left = self.records.shown(prior, source_types=true)
                    let right = self.records.shown(actual, source_types=true)
                    self.error(layout.node.token, 'E0377', `Class '{layout.node.value}' inherits from both {left} and {right}`)
                    return false
                specializations.set(family, actual)
        return true

    fn validate_inherited_members(self, layout: ClassLayout) -> None:
        let fields: map[string, string] = {}
        let methods: map[string, string] = {}
        for index in 1..layout.order.len():
            let base = self.classes.get(layout.order.get(index))
            if base is not ClassLayout:
                continue
            for name in base.fields.keys():
                let field = base.fields.get(name)
                if field is not ClassField:
                    continue
                let own_method = layout.methods.get(name)
                if own_method is ClassMethod:
                    self.error(own_method.node.token, 'E0377', `Member '{name}' hides a member of '{base.node.value}'`)
                    return
                let earlier_method = self.classes.get(methods.get(name, ''))
                if earlier_method is ClassLayout:
                    self.error(layout.node.token, 'E0377', `'{name}' is a field of '{base.node.value}' and a method of '{earlier_method.node.value}'`)
                    return
                let first = self.classes.get(fields.get(name, ''))
                if first is ClassLayout:
                    let earlier = first.fields.get(name)
                    if earlier is ClassField:
                        let first_kind = self.projected_field(layout.self_kind, first, earlier)
                        let inherited_kind = self.projected_field(layout.self_kind, base, field)
                        if first_kind != inherited_kind:
                            self.error(layout.node.token, 'E0377', `Class '{layout.node.value}' inherits field '{name}' as {first_kind} from '{first.node.value}' and as {inherited_kind} from '{base.node.value}'`)
                            return
                    if earlier is ClassField and field.constant != earlier.constant:
                        let constant = field.constant ? base.node.value : first.node.value
                        let variable = field.constant ? first.node.value : base.node.value
                        self.error(layout.node.token, 'E0377', `Class '{layout.node.value}' inherits field '{name}' as a constant from '{constant}' and as a variable from '{variable}'`)
                        return
                else:
                    fields.set(name, base.name)
            for name in base.methods.keys():
                if name == 'new':
                    continue
                let own_field = layout.fields.get(name)
                if own_field is ClassField:
                    self.error(own_field.node.token, 'E0377', `Member '{name}' hides a member of '{base.node.value}'`)
                    return
                let earlier_field = self.classes.get(fields.get(name, ''))
                if earlier_field is ClassLayout:
                    self.error(layout.node.token, 'E0377', `'{name}' is a field of '{earlier_field.node.value}' and a method of '{base.node.value}'`)
                    return
                let first = self.classes.get(methods.get(name, ''))
                if first is ClassLayout:
                    let earlier = first.methods.get(name)
                    let method = base.methods.get(name)
                    if earlier is ClassMethod and method is ClassMethod and not (earlier.is_static and method.is_static):
                        if earlier.is_static != method.is_static or not self.same_class_signature(self.member_signature(layout.self_kind, first, earlier, comparison=true), self.member_signature(layout.self_kind, base, method, comparison=true)):
                            self.error(layout.node.token, 'E0377', `C3-selected method '{name}' has incompatible signature with base '{base.node.value}'`)
                            return
                        if layout.methods.get(name) is None and self.adds_method_effects(earlier.signature, method.signature):
                            self.error(layout.node.token, 'E0375', `C3-selected method '{name}' adds effects to base '{base.node.value}'`)
                            return
                else:
                    methods.set(name, base.name)

    fn adds_method_effects(self, actual: Signature, expected: Signature) -> bool:
        for name in actual.effects:
            if not expected.effects.contains(name):
                return true
        return false

    fn same_class_signature(self, a: Signature, b: Signature) -> bool:
        if a.parameters.len() != b.parameters.len() or a.generics.names.len() != b.generics.names.len():
            return false
        let renamed: map[string, string] = {}
        for index in 0..a.generics.names.len():
            renamed.set(`${b.generics.names.get(index)}`, `${a.generics.names.get(index)}`)
        if not self.records.same_extent_type(a.return_type, self.records.substitute(b.return_type, renamed)):
            return false
        for index in 0..a.generics.names.len():
            let first = a.generics.bounds.get(a.generics.names.get(index), [])
            let second = b.generics.bounds.get(b.generics.names.get(index), [])
            if first.len() != second.len():
                return false
            for part in 0..first.len():
                if first.get(part) != self.records.substitute(second.get(part), renamed):
                    return false
        for index in 0..a.parameters.len():
            if not self.records.same_extent_type(a.parameter_types.get(index), self.records.substitute(b.parameter_types.get(index), renamed)) or a.parameters.get(index).value != b.parameters.get(index).value:
                return false
        return true

    fn projected_field(self, receiver: string, owner: ClassLayout, field: ClassField) -> string:
        let projected = self.records.class_as(receiver, owner.name)
        return self.records.substitute(field.kind, self.records.class_bindings(projected))

    fn validate_abstract_methods(self, layout: ClassLayout) -> None:
        if layout.is_abstract or not layout.ready:
            return
        let seen: set[string] = {}
        for name in layout.order:
            let owner = self.classes.get(name)
            if owner is not ClassLayout:
                continue
            for member in owner.methods.keys():
                if seen.contains(member):
                    continue
                seen.add(member)
                let method = owner.methods.get(member)
                if method is ClassMethod and method.is_abstract:
                    self.error(layout.node.token, 'E0377', `Concrete class '{layout.node.value}' does not implement abstract method '{member}'`)
                    return

    fn validate_abstract_super(self, layout: ClassLayout) -> None:
        if not layout.ready or layout.is_abstract or layout.bases.len() < 2:
            return
        let candidates: list[ClassDispatch] = []
        let methods: set[string] = {}
        let abstract_base = false
        for index in 0..layout.order.len():
            let owner = self.classes.get(layout.order.get(index))
            if owner is not ClassLayout:
                continue
            abstract_base := abstract_base or owner.is_abstract
            for name in owner.methods.keys():
                if name == 'new':
                    candidates.append(ClassDispatch { name: name, start: index })
                else if not methods.contains(name):
                    methods.add(name)
                    candidates.append(ClassDispatch { name: name, start: 0 })
        if not abstract_base:
            return
        let visited: set[string] = {}
        loop candidates.len() != 0:
            let selected = candidates.pop()
            if selected is not ClassDispatch:
                continue
            for index in selected.start..layout.order.len():
                let owner = self.classes.get(layout.order.get(index))
                if owner is not ClassLayout:
                    continue
                let method = owner.methods.get(selected.name)
                if method is not ClassMethod:
                    continue
                let key = `{index}:{selected.name}`
                if visited.contains(key):
                    break
                visited.add(key)
                if method.is_abstract and selected.start > 0:
                    self.error(layout.node.token, 'E0377', `In class '{layout.node.value}', 'super.{selected.name}' of a base calls the abstract method of base '{owner.node.value}'`,
                               help=`Override '{selected.name}' without 'super', or change the order of the bases`)
                    return
                let pending: list[Node] = []
                for statement in method.signature.body:
                    pending.append(statement)
                loop pending.len() != 0:
                    let current = pending.pop()
                    if current is Node:
                        if (current.kind == 'ClassMemberAccess' and current.value == 'super' and
                                current.children.len() > 0 and index + 1 < layout.order.len()):
                            candidates.append(ClassDispatch { name: current.children.get(0).value, start: index + 1 })
                        for child in current.children:
                            pending.append(child)
                break
