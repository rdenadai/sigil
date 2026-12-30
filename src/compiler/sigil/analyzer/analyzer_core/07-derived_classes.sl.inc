    fn unwrap_derived(self, node: Node, validate: bool = true) -> Node:
        let subject = node
        let publicly = false
        let c_layout = false
        let names: list[Node] = []
        loop subject.kind in ['DerivedAttribute', 'ReprAttribute'] or subject.kind == 'ExportDeclaration' and subject.value == 'declaration':
            if subject.kind == 'ExportDeclaration':
                publicly := true
                subject := subject.children.get(0)
            else:
                if subject.kind == 'ReprAttribute':
                    c_layout := true
                else:
                    names := subject.children.get(0).children
                subject := subject.children.get(1)
        if c_layout and subject.kind == 'RecordDeclaration':
            self.c_records.add(subject.value)
        if names.len() == 0 and not c_layout:
            return node
        if names.len() != 0:
            if validate and subject.kind in ['RecordDeclaration', 'EnumDeclaration']:
                for requested in names:
                    let name = requested.value
                    if name in ['Multipliable', 'Divisible']:
                        self.error(requested.token, 'E0410', `'{name}' cannot be derived`,
                                   note='A type decides what the product or the quotient of two of its values is',
                                   help='The protocols are Stringable, Equatable, Hashable, Comparable, Cloneable, Addable, Subtractable, Negatable, Default')
                        return subject
                    if name in ['Equatable', 'Cloneable', 'Hashable', 'Stringable']:
                        let is_record = subject.kind == 'RecordDeclaration'
                        let category = is_record ? 'record' : 'enum'
                        let advice = is_record ? 'Remove it: a record derives only Comparable, Addable, Subtractable, Negatable, and Default' :
                                     'Remove it: an enum derives only Comparable'
                        self.error(requested.token, 'E0410', `Every {category} is {name} already`, help=advice)
                        return subject
                    if subject.kind == 'EnumDeclaration' and name == 'Default':
                        self.error(requested.token, 'E0410', 'An enum cannot derive Default',
                                   note='No variant is the natural default', help='Write a function that gives the variant')
                        return subject
                    if subject.kind == 'EnumDeclaration' and name in ['Addable', 'Subtractable', 'Negatable']:
                        self.error(requested.token, 'E0410', `An enum cannot derive {name}`,
                                   note='Two values can hold different variants, which have no common fields',
                                   help='Write a function that says what each pair of variants gives')
                        return subject
            if subject.kind == 'RecordDeclaration':
                let defaults = false
                for requested in names:
                    let shape = self.records.protocol_layout(requested.value)
                    defaults := (defaults or shape is RecordLayout and shape.name == CORE_DEFAULT or
                                 requested.value in ['Addable', 'Subtractable', 'Negatable', 'Comparable'])
                if not defaults and self.modules.get('std.data.sqlite') is None and self.modules.get(JSON_MODULE) is None:
                    return node
            else if subject.kind == 'EnumDeclaration':
                for requested in names:
                    if requested.value != 'Comparable':
                        return node
            else if subject.kind != 'ClassDeclaration':
                return node
            self.derived_names.set(subject.value, names)
        return publicly ? Node('ExportDeclaration', 'declaration', node.token, [subject]) : subject

    fn derived_members(self, requested: string) -> list[string]:
        return match requested:
            'Stringable' => ['to_string']
            'Equatable' => ['equals']
            'Hashable' => ['equals', 'hash']
            'Comparable' => ['compare']
            'Cloneable' => ['clone']
            'Addable' => ['add']
            'Subtractable' => ['subtract']
            'Negatable' => ['negate']
            'Default' => ['default']
            _ => []

    fn install_class_derives(self, layout: ClassLayout, installed: set[string]) -> None:
        if installed.contains(layout.name) or layout.order.len() == 0:
            return
        installed.add(layout.name)
        for base in layout.bases:
            let parent = self.classes.get(base)
            if parent is ClassLayout and parent.module_name == layout.module_name:
                self.install_class_derives(parent, installed)
        let protocols = self.derived_names.get(layout.node.value, [])
        if protocols.len() == 0:
            return
        let seen: set[string] = {}
        let methods: map[string, Node] = {}
        for requested in protocols:
            let name = requested.value
            let members = self.derived_members(name)
            if members.len() == 0:
                let note = name in ['Multipliable', 'Divisible'] ? 'A type decides what the product or the quotient of two of its values is' : ''
                self.error(requested.token, 'E0410', `'{name}' cannot be derived`, note=note,
                           help='The protocols are Stringable, Equatable, Hashable, Comparable, Cloneable, Addable, Subtractable, Negatable, Default')
                return
            if seen.contains(name):
                self.error(requested.token, 'E0410', `'{name}' is already in this @derive`, help='Remove one of the two')
                return
            seen.add(name)
            for method in members:
                if methods.get(method) is None:
                    methods.set(method, requested)
        let hashed = methods.get('hash')
        if hashed is Node and layout.methods.get('equals') is not None and layout.methods.get('hash') is None:
            self.error(hashed.token, 'E0410', `'{layout.node.value}' declares 'equals', so its 'hash' cannot be derived`,
                       note='Two equal objects need equal hashes, and the derived \'hash\' reads every field',
                       help='Declare `fn hash(self) -> int64` from the fields that \'equals\' compares')
            return
        self.collect_derive_fields(layout, layout.derived_fields, {})
        for name, requested in methods:
            if layout.methods.get(name) is None:
                self.add_derived_method(layout, name, requested)

    fn collect_derive_fields(self, layout: ClassLayout, names: list[string], seen: set[string]) -> None:
        for base in layout.bases:
            let parent = self.classes.get(base)
            if parent is ClassLayout:
                self.collect_derive_fields(parent, names, seen)
        for name in layout.fields.keys():
            if not seen.contains(name):
                names.append(name)
                seen.add(name)

    fn add_derived_method(self, layout: ClassLayout, name: string, requested: Node) -> None:
        let inherited = self.find_class_owner(layout, name, true, inherited=true)
        let makes = name in ['add', 'subtract', 'negate', 'default']
        if inherited is ClassLayout and name not in ['clone', 'to_string']:
            let owner = inherited.node.value
            let note = (makes ? `The inherited '{name}' gives an object of '{owner}', and an override keeps its signature` :
                        'Objects of both classes compare with each other, so one class decides for them')
            let help = name == 'default' ? `Derive it in '{owner}' only` :
                       ''.join([`Derive it in '{owner}' only, or declare `, '`', `override fn {name}`, '`', ' with its signature'])
            self.error(requested.token, 'E0410', `'{layout.node.value}' cannot derive '{name}', which it inherits from '{owner}'`,
                       note=note, help=help)
            return
        if layout.is_abstract and (makes or name == 'clone'):
            let owner = layout.node.value
            if name == 'clone':
                self.error(requested.token, 'E0410', `'{owner}' is abstract, so it has no objects to copy`,
                           help=''.join(['Require ', '`', `fn clone(self) -> {owner}`, '`',
                                         ' with the body ', '`', 'pass', '`', ', and derive Cloneable in each subclass']))
            else:
                let help = name == 'default' ? 'Derive it in each subclass' :
                           ''.join([`Declare '{name}' with the body `, '`', 'pass', '`', ', and write it in each subclass'])
                self.error(requested.token, 'E0410', `'{owner}' is abstract, so '{name}' cannot make an object of it`, help=help)
            return
        let takes_other = name in ['equals', 'compare', 'add', 'subtract']
        let parameters = takes_other ? [Node('Parameter', 'other', requested.token,
                                             [Node('TypeAnnotation', 'SELF_TYPE', requested.token, [])])] : []
        let kinds = takes_other ? [layout.self_kind] : []
        let returns = match name:
            'equals' => 'bool'
            'hash' => 'int64'
            'compare' => 'int32'
            'to_string' => 'string'
            _ => layout.self_kind
        let signature = Signature(name, requested.token, parameters, kinds, returns, [], self.empty_generics)
        signature.class_callable := true
        let flags: list[Node] = []
        if inherited is ClassLayout:
            flags.append(Node('Modifier', 'OVERRIDE', requested.token, []))
        let modifiers = Node('Modifiers', '', requested.token, flags)
        let method_node = Node('ClassMethod', name, requested.token, [modifiers])
        let derived = ClassMethod(method_node, signature, is_static=name == 'default', public=true, explicit_self=name != 'default')
        # Hashable calls the Equatable operation of each field for its equals.
        derived.derived := name == 'equals' ? 'Equatable' : requested.value
        layout.methods.set(name, derived)

    fn check_derived_methods(self, layout: ClassLayout, defaults: bool = false) -> None:
        if layout.derived_fields.len() == 0:
            return
        for method in layout.methods.values():
            if method.derived == '' or (method.derived == 'Default') != defaults:
                continue
            for name in layout.derived_fields:
                let owner = self.find_class_owner(layout, name, false)
                if owner is not ClassLayout:
                    continue
                let field = owner.fields.get(name)
                if field is not ClassField:
                    continue
                if method.derived == 'Default' and field.initialized:
                    continue
                let kind = self.records.substitute(field.kind, self.records.class_bindings(self.records.class_as(layout.self_kind, owner.name)))
                if kind.contains('$') and not (method.derived == 'Comparable' and self.records.base(kind) in ['list', 'map', 'set']):
                    continue
                let problem = self.derive_field_problem(kind, method, layout.generics)
                if problem != '':
                    let anchor = owner.name == layout.name ? field.node.token : method.node.token
                    let help = self.default_help(problem)
                    if method.derived == 'Cloneable':
                        let failure = self.records.clone_problem(kind, layout.generics)
                        if failure is CloneProblem:
                            help := failure.help
                    if method.derived == 'Comparable':
                        let failure = self.records.order_problem(kind, layout.generics)
                        if failure is OrderProblem:
                            help := failure.help
                    self.error(anchor, 'E0410', `'{layout.node.value}' cannot derive {method.derived}: the field '{name}' does not have it`, note=problem, help=help)
                    break

    fn check_inherited_clone(self, layout: ClassLayout) -> None:
        if layout.is_abstract or layout.methods.get('clone') is not None or not self.records.has_core_method(layout.self_kind, 'clone'):
            return
        let inherited = self.find_class_owner(layout, 'clone', true, inherited=true)
        if inherited is ClassLayout:
            # A persistent base shares its own immutable representation.
            # A subclass with additional fields still needs its own snapshot.
            if self.records.persistent_collection(inherited.name) or self.records.standard_value_class(inherited.name):
                return
            let name = layout.node.value
            self.error(layout.node.token, 'E0377', `Class '{name}' inherits 'clone', which gives an object of '{inherited.node.value}'`,
                       note=`The copy of a '{name}' would lose its class and its fields`,
                       help=''.join(['Write `@derive(Cloneable)` before ', `'{name}', or declare `, '`', `override fn clone(self) -> {name}`, '`']))

    fn check_derived_use(self, receiver: string, owner: ClassLayout, method: ClassMethod, token: Token) -> bool:
        if method.derived in ['', 'Stringable'] or self.records.arguments(receiver).len() == 0:
            return true
        if method.derived == 'Cloneable':
            return self.check_clone(receiver, token) != ''
        if method.derived == 'Comparable' and not receiver.contains('$'):
            let problem = self.records.order_problem(receiver, self.active_generics)
            if problem is OrderProblem:
                let shown = self.records.shown(receiver, source_types=true)
                self.error(token, 'E0305', `'{shown}' has no 'compare'`, note=problem.note, help=problem.help)
                return false
            return true
        for name in owner.derived_fields:
            let holder = self.find_class_owner(owner, name, false)
            if holder is not ClassLayout:
                continue
            let field = holder.fields.get(name)
            if field is not ClassField or not field.kind.contains('$') or method.derived == 'Default' and field.initialized:
                continue
            let kind = self.projected_field(receiver, holder, field)
            if kind.contains('$'):
                continue
            let problem = self.derive_field_problem(kind, method, self.active_generics)
            if problem != '':
                let shown = self.records.shown(receiver, source_types=true)
                let context = `Field '{holder.node.value}.{name}': {problem}`
                let code = method.derived == 'Default' ? 'E0362' : 'E0305'
                self.error(token, code, `'{shown}' has no '{method.signature.name}'`, note=context)
                return false
        return true

    fn derive_field_problem(self, kind: string, method: ClassMethod, active: GenericParameters) -> string:
        let shown = self.records.shown(kind)
        let name = method.signature.name
        let task = self.records.holds_task(kind)
        if method.derived == 'Comparable':
            let ordering = self.records.order_problem(kind, active)
            if ordering is OrderProblem:
                return ordering.note != '' ? ordering.note : `Values of type {self.records.shown(kind, source_types=true)} have no order`
            return ''
        if method.derived == 'Equatable':
            return task ? 'Task values have no ==' : ''
        if method.derived == 'Hashable':
            return self.records.hashable(kind, active, 0) and not task ? '' : `Values of type {shown} cannot be hashed`
        if method.derived == 'Stringable':
            if self.records.contains_callable(kind):
                return 'A function has no text'
            return task ? `Values of type {shown} cannot be printed` : ''
        if method.derived == 'Cloneable':
            let problem = self.records.clone_problem(kind, active)
            return problem is CloneProblem ? problem.note : ''
        if method.derived == 'Default':
            return self.derived_default_problem(kind, {})
        return self.records.value_conformance(kind, method.derived, active) == '' ? '' : `Values of type {shown} have no '{name}'`

    fn derived_default_problem(self, kind: string, pending: set[string]) -> string:
        let refined = self.records.refinements.get(kind)
        if refined is RefinementLayout:
            return refined.has_default ? '' : refined.default_reason
        if self.records.base(kind) == 'Result':
            return `{self.records.shown(kind, source_types=true)} has no value that is a natural default`
        if self.records.base(kind) == 'Matrix':
            return 'A matrix needs its number of rows and columns'
        if self.records.base(kind) == 'tuple...':
            return `A {self.records.shown(kind, source_types=true)} has one element or more`
        if self.records.base(kind) == 'tuple':
            for part in self.records.arguments(kind):
                let problem = self.derived_default_problem(part, pending)
                if problem != '':
                    return problem
            return ''
        if self.records.base(kind) == 'array':
            let parts = self.records.arguments(kind)
            return parts.get(1) == '0' ? '' : self.derived_default_problem(parts.get(0), pending)
        if (text_scalar(kind) or kind == 'none' or kind.contains('$') or
            self.records.base(kind) in ['Option', 'list', 'map', 'set']):
            return ''
        let storage_layout = self.records.get(kind)
        if storage_layout is RecordLayout:
            if storage_layout.static_methods.get('default') is Signature:
                if pending.len() >= 64 or pending.contains(kind):
                    return `The default of '{storage_layout.source_name}' needs another '{storage_layout.source_name}', without an end`
                pending.add(kind)
                let bindings = self.records.bindings(storage_layout, kind)
                for field in storage_layout.fields:
                    if field.has_default:
                        continue
                    let part = self.records.substitute(field.kind, bindings)
                    let problem = self.derived_default_problem(part, pending)
                    if problem != '':
                        return `Field '{storage_layout.source_name}.{field.name}': {problem}`
                pending.remove(kind)
                return ''
            for request in self.derived_names.get(storage_layout.source_name, []):
                let shape = self.records.protocol_layout(request.value)
                if shape is RecordLayout and shape.name == CORE_DEFAULT and storage_layout.generics.names.len() == 0:
                    return ''
        let owner = self.classes.get(self.records.base(kind))
        if owner is not ClassLayout:
            return `Values of type {self.records.shown(kind)} have no default`
        let provider = self.find_class_owner(owner, 'default', true)
        let fallback = provider is ClassLayout ? provider.methods.get('default') : None
        if fallback is not ClassMethod or provider is not ClassLayout or not fallback.is_static:
            return `The class '{owner.node.value}' has no static method 'default'`
        if (provider.name != owner.name or fallback.signature.parameters.len() != 0 or
            fallback.signature.return_type != owner.self_kind or fallback.signature.effects.len() != 0):
            return `'{provider.node.value}.default' is default, which gives no plain '{owner.node.value}'`
        if fallback.derived != 'Default':
            return ''
        if pending.contains(kind) or pending.len() >= 64:
            return `The default of '{owner.node.value}' needs another '{owner.node.value}', without an end`
        pending.add(kind)
        for name in owner.derived_fields:
            let holder = self.find_class_owner(owner, name, false)
            if holder is not ClassLayout:
                continue
            let field = holder.fields.get(name)
            if field is ClassField and not field.initialized:
                let problem = self.derived_default_problem(self.projected_field(kind, holder, field), pending)
                if problem != '':
                    let _ = pending.remove(kind)
                    return `Field '{holder.node.value}.{name}': {problem}`
        let _ = pending.remove(kind)
        return ''
