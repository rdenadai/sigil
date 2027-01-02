    fn register_layouts(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind == 'EnumDeclaration':
                self.register_enum(node)
                continue
            if node.kind != 'RecordDeclaration' and node.kind != 'ProtocolDeclaration':
                continue
            let header = node.children.get(0)
            let generics = node.kind == 'ProtocolDeclaration' and header.children.len() == 0 ?
                GenericParameters() : self.generic_names(header, node.token)
            if node.kind == 'RecordDeclaration':
                if self.records.named_type(node.value) or self.records.contains(node.value) or self.records.enum_type(node.value) is not None or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Record '{node.value}' already declared`)
                    return
                let _ = self.records.shadow_prelude_protocol(node.value)
                self.records.declare(node.value, node.token, generics, self.record_identity(node.value))
                if self.c_records.contains(node.value):
                    let layout = self.records.get(node.value)
                    if layout is RecordLayout:
                        layout.c_layout := true
            else:
                let canonical = self.record_identity(node.value)
                let previous = self.records.protocol_layout(node.value)
                if previous is RecordLayout and (previous.name == canonical or not self.records.shadow_prelude_protocol(node.value)):
                    self.skip(node.token)
                    return
                self.records.declare_protocol(node.value, node.token, generics, qualified=canonical)
                let layout = self.records.protocol_layout(canonical)
                if layout is RecordLayout:
                    for member in node.children:
                        if member.kind != 'ProtocolAssociatedType':
                            continue
                        let name = member.value
                        if layout.associated_types.contains(name):
                            self.error(node.token, 'E0360', `Duplicate associated type '{name}'`)
                            return
                        if generics.names.contains(name):
                            self.error(node.token, 'E0360', `Protocol '{node.value}' associated type conflicts with type parameter '{name}'`)
                            return
                        layout.associated_types.append(name)
                        generics.names.append(name)
                self.protocol_nodes.set(canonical, node)
        let selector = self.records.prelude.get('MapPart')
        if (selector is Node and selector.kind == 'EnumDeclaration' and self.records.enum_type('MapPart') is None and
            not self.records.named_type('MapPart') and not self.imported_name('MapPart') and self.uses_map_part(nodes)):
            self.register_enum(selector, 'sigil_module_3_std_8_language_4_core___MapPart')
        for node in nodes:
            if node.kind == 'ProtocolDeclaration':
                let required_layout = self.records.protocol_layout(node.value)
                if required_layout is RecordLayout:
                    self.define_protocol(node, required_layout)
            else if node.kind == 'RecordDeclaration':
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    self.set_generic_bounds(node.children.get(0), node.token, layout.generics)
            if self.errors.len() != 0 and self.errors.get(self.errors.len() - 1).code == 'E0361':
                # The remaining declarations may depend on the same unresolved type.
                return
        for node in nodes:
            if node.kind == 'RecordDeclaration':
                let layout = self.records.get(node.value)
                if layout is RecordLayout and not self.record_is_delayed(node):
                    self.define_record(node, layout)
            else if node.kind == 'EnumDeclaration' and not self.record_needs_inference(node):
                self.define_enum(node)

    fn define_enum(self, node: Node) -> None:
        if node.children.len() == 0:
            return
        let enumeration = self.records.enum_type(node.value)
        if enumeration is EnumLayout:
            self.set_generic_bounds(node.children.get(0), node.token, enumeration.generics)
            for index in 1..node.children.len():
                let variant = node.children.get(index)
                let layout = self.records.get(variant.value)
                if layout is RecordLayout:
                    self.define_enum_variant(variant, enumeration, layout)
                    for field in layout.fields:
                        if self.records.growing_enum_field(field.kind, enumeration):
                            self.error(node.token, 'E0379', `The type of field '{field.name}' of '{variant.value}' has no end`,
                                       note='Each level of the value needs a larger type than the level above it',
                                       help=`Use the type parameters of '{enumeration.source_name}' as they are`)
                            return

    fn uses_map_part(self, nodes: list[Node]) -> bool:
        for node in nodes:
            if node.value == 'MapPart' or self.uses_map_part(node.children):
                return true
        return false

    fn register_enum(self, node: Node, qualified: string = '') -> None:
        let header = node.children.get(0)
        if self.records.contains(node.value) or self.records.enum_type(node.value) is not None or self.imported_name(node.value):
            self.error(node.token, 'E0360', `Enum '{node.value}' already declared`)
            return
        let generics = self.generic_names(header, node.token)
        let enumeration = self.records.declare_enum(node.value, qualified == '' ? self.record_identity(node.value) : qualified, generics)
        for index in 1..node.children.len():
            let variant = node.children.get(index)
            let parts = variant.value.split('.')
            let name = parts.get(parts.len() - 1)
            if enumeration.records.get(name) is not None:
                self.error(variant.token, 'E0360', `Variant '{variant.value}' already declared`)
                return
            let canonical = self.module_name == '' and qualified == '' ? variant.value : `{enumeration.name}::{name}`
            self.records.declare(variant.value, variant.token, generics, canonical)
            self.records.add_variant(enumeration, name, canonical)

    fn record_identity(self, name: string) -> string:
        if self.module_name == '':
            return name
        let address = self.module_name == '$entry' ? '0entry' : self.module_name
        let parts = ['sigil_module_']
        for segment in address.split('.'):
            parts.append(`{segment.len()}_{segment}_`)
        parts.append(`__{name}`)
        return ''.join(parts)

    fn define_protocol(self, node: Node, required_layout: RecordLayout) -> None:
        let name = required_layout.name
        if self.defined_protocols.contains(name):
            return
        self.protocol_stack.append(name)
        self.define_protocol_members(node, required_layout)
        let _ = self.protocol_stack.pop()
        self.defined_protocols.add(name)

    fn define_protocol_members(self, node: Node, required_layout: RecordLayout) -> None:
        let parents: set[string] = {}
        for parent in node.children.get(1).children:
            let name = parent.value
            let display = type_source(parent)
            let layout = self.records.protocol_layout(self.records.value_protocol_name(name))
            if layout is not RecordLayout:
                if self.records.contains(name) or self.records.class_types.get(name) is not None or self.records.enum_type(name) is not None or parent.token.kind != 'IDENTIFIER':
                    self.error(parent.token, 'E0372', `Protocol '{node.value}' can extend only protocols, and '{display}' is not one`)
                else if self.records.prelude.get(name) is not None or name.contains('.') or name in ['Error', 'Show', 'Hashable', 'Equatable', 'Comparable', 'Addable', 'Stringable', 'Iterable', 'Closeable', 'Cloneable', 'Default', 'Parsable', 'Bounded', 'Reversible', 'Container', 'Indexable', 'Collection', 'Sequence']:
                    self.skip(parent.token)
                else:
                    self.error(parent.token, 'E0361', `Unknown protocol '{name}'`)
                return
            let read = self.records.read_bound(parent, required_layout.generics, parent.token)
            let kind = match read:
                Ok(applied) => self.records.value_protocol_name(applied)
                Err(problem) => self.annotation_issue(problem)
            if kind == '':
                return
            if parents.contains(kind):
                self.error(parent.token, 'E0386', `Protocol '{node.value}' names the parent '{display}' twice`)
                return
            parents.add(kind)
            if self.protocol_stack.contains(layout.name):
                let cycle = false
                for name in self.protocol_stack:
                    cycle := cycle or name == layout.name
                    if cycle and not self.protocol_cycles.contains(name):
                        self.protocol_cycles.add(name)
                        let member = self.protocol_nodes.get(name)
                        if member is Node:
                            self.error(member.token, 'E0386', `Protocol '{member.value}' extends itself`)
                return
            let declaration = self.protocol_nodes.get(layout.name)
            let error_count = self.errors.len()
            if declaration is Node:
                self.define_protocol(declaration, layout)
            if self.unsupported is not None or self.errors.len() != error_count or self.protocol_cycles.contains(layout.name):
                return
            self.inherit_protocol(required_layout, layout, kind, node.token)
            required_layout.parents.append(kind)
        self.set_generic_bounds(node.children.get(0), node.token, required_layout.generics)
        let own: set[string] = {}
        for entry in node.children:
            let finishing = entry.kind == 'FinishingMethod'
            let member = finishing ? entry.children.get(0) : entry
            if member.kind in ['TypeParameters', 'Parents', 'EmptyMember', 'ProtocolAssociatedType']:
                continue
            if own.contains(member.value):
                self.skip(member.token)
                return
            own.add(member.value)
            if member.kind == 'ProtocolMethod':
                self.define_requirement(required_layout, member, finishing)
                continue
            if member.kind != 'ProtocolField' or member.children.len() == 0 or member.children.get(0).kind != 'TypeAnnotation':
                self.skip(member.token)
                return
            let written = member.children.get(0)
            if self.mentions_protocol_self(written):
                let display = type_source(written)
                self.error(member.token, 'E0386', `Protocol '{required_layout.source_name}' field '{member.value}' uses unsupported nested Self type '{display}'`)
                return
            let kind = self.annotation(written, required_layout.generics)
            if kind == '':
                return
            let previous = required_layout.field(member.value)
            if previous is RecordField:
                if previous.kind != kind:
                    self.protocol_conflict(required_layout, member.value, member.token, `a field {member.value}: {self.records.shown(kind, source_types=true)}`)
                    return
            else if required_layout.methods.get(member.value) is not None:
                self.protocol_conflict(required_layout, member.value, member.token, `a field {member.value}: {self.records.shown(kind, source_types=true)}`)
                return
            else:
                # A named protocol field is a mutable requirement in the current language.
                required_layout.add(RecordField { name: member.value, kind: kind, has_default: false, mutable: true })

    fn mentions_protocol_self(self, node: Node) -> bool:
        if node.kind == 'TypeAnnotation' and node.value == 'SELF_TYPE':
            return true
        for child in node.children:
            if self.mentions_protocol_self(child):
                return true
        return false

    fn requirement_description(self, method: ClassMethod) -> string:
        let signature = method.signature
        let parts: list[string] = []
        if not method.is_static:
            parts.append('self')
        for index in 0..signature.parameters.len():
            let name = signature.parameters.get(index).value
            let kind = self.records.shown(signature.parameter_types.get(index), source_types=true)
            parts.append(`{name}: {kind}`)
        let label = method.is_static ? 'static method' : 'method'
        let output = self.records.shown(signature.return_type, source_types=true)
        return `a {label} {signature.name}({', '.join(parts)}) -> {output}`

    fn protocol_conflict(self, layout: RecordLayout, name: string, token: Token, second: string, origin: string = '') -> None:
        let method = layout.methods.get(name)
        let field = layout.field(name)
        let first = method is ClassMethod ? self.requirement_description(method) :
                    field is RecordField ? `a field {name}: {self.records.shown(field.kind, source_types=true)}` : name
        let previous = 'a parent'
        let next = 'its own body'
        if origin != '':
            next := `'{origin}'`
            for ancestor in layout.parents:
                let parent = self.records.protocol_layout(ancestor)
                if parent is RecordLayout and (parent.field(name) is not None or parent.methods.get(name) is not None):
                    previous := `'{parent.source_name}'`
                    break
        self.error(token, 'E0386', `Protocol '{layout.source_name}' gets two different requirements named '{name}'`,
                   note=`{previous} has {first}, and {next} has {second}`, help='A type could never have both. Rename one of them')

    fn same_protocol_method(self, first: ClassMethod, second: ClassMethod) -> bool:
        return (first.is_static == second.is_static and first.signature.return_type == second.signature.return_type and
                first.signature.parameter_types == second.signature.parameter_types and
                not self.adds_method_effects(first.signature, second.signature) and
                not self.adds_method_effects(second.signature, first.signature))

    fn inherit_protocol(self, target: RecordLayout, parent: RecordLayout, kind: string, token: Token) -> None:
        let bindings = self.records.bindings(parent, kind)
        for field in parent.fields:
            let inherited = self.records.substitute(field.kind, bindings)
            let previous = target.field(field.name)
            if previous is RecordField:
                if previous.kind != inherited:
                    self.protocol_conflict(target, field.name, token, `a field {field.name}: {self.records.shown(inherited, source_types=true)}`, parent.source_name)
                    return
            else if target.methods.get(field.name) is not None:
                self.protocol_conflict(target, field.name, token, `a field {field.name}: {self.records.shown(inherited, source_types=true)}`, parent.source_name)
                return
            else:
                target.add(RecordField { ...field, kind: inherited })
        for name in parent.methods.keys():
            let method = parent.methods.get(name)
            if method is not ClassMethod:
                continue
            if target.field(name) is not None:
                self.protocol_conflict(target, name, token, self.requirement_description(method), parent.source_name)
                return
            let signature = method.signature
            let parameters: list[string] = []
            for parameter in signature.parameter_types:
                parameters.append(self.records.substitute(parameter, bindings))
            let returns = self.records.substitute(signature.return_type, bindings)
            let substituted = Signature(name, signature.token, signature.parameters, parameters, returns, [], signature.generics)
            substituted.module_name := signature.module_name
            substituted.finish_parameter := signature.finish_parameter
            substituted.default_effects := signature.default_effects
            if signature.class_bindings.len() == 0:
                substituted.class_bindings := bindings
            else:
                for variable, argument in signature.class_bindings:
                    substituted.class_bindings.set(variable, self.records.substitute(argument, bindings))
            substituted.pure := signature.pure
            substituted.blocking := signature.blocking
            substituted.asynchronous := signature.asynchronous
            substituted.effects := signature.effects
            let inherited = ClassMethod(method.node, substituted, is_static=method.is_static, public=true, explicit_self=method.explicit_self)
            let existing = target.methods.get(name)
            if existing is ClassMethod and not self.same_protocol_method(existing, inherited):
                self.protocol_conflict(target, name, token, self.requirement_description(inherited), parent.source_name)
                return
            if existing is None or inherited.signature.pure or existing is ClassMethod and existing.signature.blocking and not inherited.signature.blocking:
                target.methods.set(name, inherited)

    fn define_requirement(self, layout: RecordLayout, method: Node, finishing: bool) -> None:
        let parts = method.children.get(1).children
        let static_method = class_modifier(method, 'STATIC')
        if parts.len() != 5:
            if not static_method:
                self.error(method.token, 'E0386', `Protocol method '{method.value}' must declare 'self' as its first parameter`)
            else:
                self.skip(method.token)
            return
        let params = parts.get(0)
        let effect_list = parts.get(4)
        let asynchronous = params.value.starts_with('async+')
        if params.value not in ['++', '+pure+', 'async++', 'async+pure+'] or parts.get(3).children.len() != 0:
            self.skip(method.token)
            return
        if static_method and effect_list.children.len() != 0:
            self.error(method.token, 'E0386', `Static requirement '{method.value}' cannot perform effects`,
                       help='Require an instance method, or pass the value in')
            return
        if asynchronous and effect_list.children.len() != 0:
            self.error(method.token, 'E0374', 'async functions cannot declare effects',
                           help='Handle the effects inside the async function body')
            return
        let required = self.declared_effects(effect_list, protocol_requirement=true)
        if required is not list[string]:
            # The other declarations and the bodies are still checked.
            self.invalid_overrides += 1
            return
        let blocking = false
        for item in effect_list.children:
            blocking := blocking or item.value == 'Blocking'
        if not static_method and (params.children.len() == 0 or params.children.get(0).value != 'self'):
            self.error(method.token, 'E0386', `Protocol method '{method.value}' must declare 'self' as its first parameter`)
            return
        let scope = GenericParameters()
        for name in layout.generics.names:
            scope.names.append(name)
            scope.bounds.set(name, layout.generics.bounds.get(name, []))
        scope.names.append('Self')
        let parameters: list[Node] = []
        let kinds: list[string] = []
        for index in (static_method ? 0 : 1)..params.children.len():
            let parameter = params.children.get(index)
            if parameter.children.len() < 1 or parameter.children.len() > 2:
                self.skip(parameter.token)
                return
            let annotation = parameter.children.get(0)
            let kind = self.annotation(annotation, scope)
            if kind == '':
                return
            if not static_method and kind != '$Self' and self.mentions_protocol_self(annotation):
                let written = type_source(annotation)
                self.error(method.token, 'E0386', `Protocol '{layout.source_name}' method '{method.value}' uses unsupported nested Self type '{written}'`)
                return
            parameters.append(parameter)
            kinds.append(kind)
        let returns = parts.get(1).children
        let output = returns.len() == 0 ? 'none' : self.annotation(returns.get(0), scope)
        if output == '':
            return
        if not static_method and returns.len() > 0 and output not in ['$Self', 'Option[$Self]'] and self.mentions_protocol_self(returns.get(0)):
            let written = type_source(returns.get(0))
            self.error(method.token, 'E0386', `Protocol '{layout.source_name}' method '{method.value}' uses unsupported nested Self type '{written}'`)
            return
        if finishing and not self.check_finishing_operator(method, kinds, output, '$Self'):
            return
        let produced = asynchronous ? self.records.apply_type('Task', [output]) : output
        let signature = Signature(method.value, method.token, parameters, kinds, produced, [], self.empty_generics)
        signature.finish_parameter := finishing ? 'self' : ''
        signature.asynchronous := asynchronous
        signature.module_name := self.module_name
        signature.blocking := blocking
        signature.effects := required
        signature.pure := (not blocking and required.len() == 0 and
                           (params.value in ['+pure+', 'async+pure+'] or effect_list.value == 'explicit'))
        let requirement = ClassMethod(method, signature, is_static=static_method, public=true, explicit_self=not static_method)
        let existing = layout.methods.get(method.value)
        if layout.field(method.value) is not None or existing is ClassMethod and not self.same_protocol_method(existing, requirement):
            self.protocol_conflict(layout, method.value, method.token, self.requirement_description(requirement))
        else if existing is None or requirement.signature.pure or existing is ClassMethod and existing.signature.blocking and not blocking:
            layout.methods.set(method.value, requirement)

    fn stored_pointer_error(self, owner: string, kind: string, token: Token) -> None:
        self.error(Token { ...token, end_column: 0 }, 'E0338', `{owner} of type {self.records.shown(kind, source_types=true)} stores a C pointer; ptr[T] and cstring cannot be stored in collections, Option, Result, tuples, unions, fields or type arguments`)

    fn declaration(self, node: Node) -> None:
        let discards = node.value == '_' and node.kind == 'VariableDeclaration' and node.children.len() == 1
        # A parameter named `_` is a name of the scope, and a `let _` there declares it again.
        if discards and (self.scope != '' or self.parent_scopes.len() > 0 ? self.local_names : self.module_names).get('_', -1) == -1:
            let result = self.expression_type(node.children.get(0))
            if result != '':
                let hidden = `_.{node.token.line}.{node.token.column}`
                self.bind_declaration(node, result, None, binding_name=hidden)
            return
        if node.children.len() == 0:
            let name = node.value
            let advice = ''.join(['Declare it, as in `', name, ': Option[int32] = None`, or assign it a value later'])
            self.error(Token { ...node.token, end_column: 0 }, 'E0300', `Cannot infer the type of '{name}' from None`, help=advice)
            return
        let scoped = self.scope != '' or self.parent_scopes.len() > 0
        let names = scoped ? self.local_names : self.module_names
        if not scoped and (self.records.contains(node.value) or self.records.enum_type(node.value) is not None or self.records.class_types.get(node.value) is not None):
            self.skip(node.token)
            return
        if names.get(node.value, -1) != -1 or (not scoped and (self.functions.get(node.value, -1) >= 0 or self.imported_name(node.value))):
            self.error(node.token, 'E0360', `Variable '{node.value}' already declared in this scope`)
            return
        let first = node.children.get(0)
        let annotated = first.kind == 'TypeAnnotation'
        let written = annotated ? self.annotation(first, storage=node.token) : ''
        if annotated and written == '':
            return
        if annotated and node.children.len() != 2:
            if written in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'char', 'complex', 'ellipsis', 'none', 'string']:
                self.bind_declaration(node, written, integer_type(written) ? 0 : None)
                return
            let shown = self.records.shown(written, source_types=true)
            let message = `'{node.value}' needs a value: a name of type {shown} cannot start without one`
            if self.records.refinements.get(written) is RefinementLayout:
                self.error(node.token, 'E0300', message, help='Write a value that satisfies its condition')
            else if self.records.base(written) == 'Option':
                self.error(node.token, 'E0300', message, help='Write `= None` to start without one')
            else:
                self.error(node.token, 'E0300', message)
            return
        let initializer = annotated ? node.children.get(1) : first
        let callable_required: int64 = -1
        let callable_kind: string = ''
        if initializer.kind == 'Identifier' and self.callable_written(written) and self.lookup(initializer.value) < 0:
            let position = self.functions.get(initializer.value, -1)
            if position >= 0:
                let candidate = self.signatures.get(position)
                callable_required := self.required_arguments(candidate.parameters)
                let allowed = callable_effects(written)
                let missing = false
                for requested in candidate.effects:
                    if not allowed.contains(requested):
                        missing := true
                if missing:
                    let names: list[string] = []
                    for name in candidate.effects:
                        let definition = self.exports.effect_catalog.get(name)
                        names.append(definition is EffectOperations ? definition.name : name)
                    names.sort()
                    let described = ''.join([candidate.name, ' & {', ', '.join(names), '}'])
                    self.error(node.token, 'E0300', `Cannot assign {described} to callable`,
                               note='The declaration requires callable', help='Provide a value of type callable')
                    return
                if not allowed.contains('Blocking'):
                    self.function_references.append(FunctionReference(candidate, node.token, assignment=true))
        if self.records.base(written) == 'array' and initializer.kind == 'ArrayLiteral':
            let length = self.records.arguments(written).get(1)
            if length != '?' and string(initializer.children.len()) != length:
                self.error(node.token, 'E0380', `Array literal has length {initializer.children.len()}, expected {length}`)
                return
        let first_variant = self.open_variants.len()
        let open_result_start = self.open_results.len()
        let diagnostics = self.errors.len()
        let previous_name = self.open_name
        self.open_name := node.value
        let actual = self.expression_type(initializer, written, explicit_place=annotated)
        self.open_name := previous_name
        if annotated and initializer.kind in ['ListLiteral', 'ArrayLiteral', 'SetLiteral', 'MapLiteral'] and self.errors.len() > diagnostics:
            let issue = self.errors.get(diagnostics)
            if issue.code in ['E0300', 'E0305'] and issue.message.contains('cannot become a value of protocol'):
                self.errors.set(diagnostics, AnalysisIssue { ...issue, token: node.token })
        if initializer.kind == 'LambdaExpression' and self.callable_written(actual):
            let parameters = initializer.children.get(0).children
            let required = self.required_arguments(parameters)
            if required < parameters.len():
                callable_required := required
        if actual != '' and self.callable_written(written):
            callable_kind := actual
        if (not self.records.c_memory_kind(actual) and self.records.stores_c_pointer(actual) or
            not self.records.c_memory_kind(written) and self.records.stores_c_pointer(written)):
            self.stored_pointer_error('A value', written == '' ? actual : written, node.token)
            return
        if actual == '':
            if self.errors.len() > diagnostics:
                let issue = self.errors.get(diagnostics)
                # A failed evaluation already describes the cause. Keep the
                # declaration so every use does not add an unknown-name error.
                if annotated and issue.code == 'E0361':
                    # A failed lookup in the initializer does not hide the
                    # declared type from independent checks on later uses.
                    self.bind_declaration(node, written, None)
                else if (initializer.kind == 'HandleExpression' or issue.code in ['E0375', 'E0380', 'E0401'] or
                    issue.code in ['E0406', 'E0407', 'E0408', 'E0409']):
                    self.bind_declaration(node, '', None)
            return
        if self.records.has_open_enum(actual):
            if not annotated and first_variant < self.open_variants.len():
                let opened = self.open_variants.get(first_variant)
                self.error(opened.token, 'E0373', `Cannot infer the type of '{node.value}' from a variant`, help=opened.advice)
            else:
                self.skip(initializer.token)
            self.bind_declaration(node, '', None)
            return
        if self.records.base(written) == 'Option' and signed_integer_literal(initializer) is not None:
            let payload = written
            loop self.records.base(payload) == 'Option':
                payload := self.records.arguments(payload).get(0)
            if payload == 'int8':
                if not self.fits_narrow_literal(payload, initializer):
                    return
                actual := payload
        if floating_type(written) and integer_type(actual) and signed_integer_literal(initializer) is not None:
            actual := written
        if not annotated and (actual == 'Unknown' or (self.records.base(actual) == 'Result' and self.records.arguments(actual).contains('Unknown'))):
            if open_result_start < self.open_results.len():
                self.errors.append(self.open_results.get(self.open_results.len() - 1))
            else:
                self.error(node.token, 'E0373', 'Inferred value has no concrete type (Unknown)')
            self.bind_declaration(node, '', None)
            return
        let inferred = actual == 'none' and initializer.kind == 'NoneLiteral' ? self.records.apply_type('Option', ['Unknown']) : actual
        let declared = annotated ? written : inferred
        if not annotated and floating_type(declared):
            self.mark_float_placement(initializer, true)
        if self.records.merges_collection_keys(declared, actual):
            self.merged_key_error(initializer.token, declared, actual)
            return
        let cycle = self.records.frozen_class_cycle(declared)
        if cycle != '':
            self.error(node.token, 'E0379', `Recursive class field involving '{cycle}'`)
            return
        let number = integer_type(actual) and integer_type(declared) ? self.integer_constant(initializer) : None
        if number is not None and not fits_integer(declared, number ?? 0):
            let value = number ?? 0
            self.error(node.token, 'E0380', `Value {value} out of range for {declared}`)
            self.bind_declaration(node, declared, None)
            return
        else if not self.can_store(declared, actual, initializer, node.token):
            let wanted = self.records.shown(declared, source_types=true)
            let supplied = self.method_value_label(initializer, self.records.shown(actual, source_types=true).replace('@open', 'Unknown'))
            if declared.starts_with('.refined.') and initializer.kind != 'CoalesceExpression':
                self.error(initializer.token, 'E0300', `Cannot assign {supplied} to {wanted}`)
                return
            self.error(node.token, 'E0300', `Cannot assign {supplied} to {wanted}`,
                       note=self.union_conversion_note(declared, actual, `The declaration requires {wanted}`),
                       help=self.place_help(initializer, actual, declared, `Provide a value of type {wanted}`))
        else if declared != actual and number is int64 and initializer.kind == 'BinaryExpression' and self.fixed_integer(initializer):
            # Changing the storage width of a fixed expression also changes
            # the width at which its proven value is materialized.
            self.annotate(initializer, declared, '@integer-constant', string(number))
        else if declared != actual and self.records.base(declared) == 'Iterator' and self.records.base(actual) == 'Iterator':
            self.annotate(initializer, declared, '@iterator-conversion', actual)
        let scalar: Option[ScalarConstant] = None
        if node.kind == 'ConstantDeclaration' and text_scalar(declared) and number is None:
            let known = self.literal_binding_value(initializer, declared)
            if known is ConstantValue:
                scalar := match constant_cast(declared, known):
                    Ok(value) => ScalarConstant { number: value.number, real: value.real, text: value.text }
                    Err(_) => None
        if self.check_budget.checking and node.kind == 'ConstantDeclaration':
            # Rechecking this initializer after a shadowing let must keep its original bindings.
            self.remember_constant_names(initializer)
        self.bind_declaration(node, declared, number, callable_required=callable_required, callable_kind=callable_kind, scalar=scalar)
        if node.kind == 'ConstantDeclaration' and node.value != '_':
            self.remember_constant_aggregate(initializer, declared)
            if self.scope == '' and self.parent_scopes.len() == 0 and not annotated and self.literal_collection(initializer):
                self.exports.proof_collections.set(node.value, initializer)
        if self.check_budget.checking and node.kind == 'ConstantDeclaration':
            self.constant_initializers.set(self.bindings.len() - 1, initializer)
        if integer_type(declared) and self.pending_integer(initializer):
            self.pending_integer_bindings.add(self.bindings.len() - 1)
        if declared == 'Option[Unknown]':
            self.inferred_options.append(self.bindings.len() - 1)
        self.track_receiver_alias(self.bindings.len() - 1, declared, initializer)
        if actual.starts_with('tuple[') and self.records.contains_callable(actual):
            let names = self.tuple_callable_names(initializer)
            if names.len() > 0:
                self.tuple_signatures.set(self.bindings.len() - 1, names)
        if self.scope != '' and self.callable_written(actual):
            self.remember_callable(self.bindings.len() - 1, initializer)
            if initializer.kind in ['Parenthesized', 'TernaryExpression']:
                self.remember_callback_choice(self.bindings.len() - 1, initializer)
        if self.scope != '' and self.records.base(actual).starts_with('fn:'):
            let target = self.top_level_routine(initializer)
            if target is Signature and target.generics.names.len() == 0:
                self.callable_initializers.set(self.bindings.len() - 1, target)

    fn required_arguments(self, parameters: list[Node]) -> int64:
        # The parameters without a default are the ones a call must give.
        let required: int64 = 0
        for parameter in parameters:
            if parameter.children.len() < 2:
                required += 1
        return required

    fn bind_declaration(self, node: Node, declared: string, number: Option[int64], immutable_pattern: bool = false, binding_name: string = '', callable_required: int64 = -1, callable_kind: string = '', scalar: Option[ScalarConstant] = None) -> None:
        let name = node.value == '_' and binding_name == '' ? `_.{node.token.line}.{node.token.column}` :
                   binding_name == '' ? node.value : binding_name
        let scope = self.scope != '' ? self.scope : 'module'
        let index = self.bindings.len()
        let scoped = self.scope != '' or self.parent_scopes.len() > 0
        let shadowing = self.try_scope_depth != 0 and scoped and name != '_' and self.lookup(name) >= 0
        let local_name = shadowing ? `.sigil.block.{node.token.line}.{node.token.column}.{name}` : ''
        if scoped:
            self.local_names.set(name, index)
        else:
            self.module_names.set(name, index)
        let immutable = immutable_pattern or node.kind == 'ConstantDeclaration'
        if not immutable and number is not None:
            self.known_integers.set(index, number ?? 0)
        self.bindings.append(Binding {
            name: name,
            type_name: declared,
            scope: scope,
            token: node.token,
            mutable: not immutable,
            integer_value: immutable ? number : None,
            scalar_constant: scalar,
            module_name: scoped ? '' : self.module_name,
            local_name: local_name,
            callable_required: callable_required,
            callable_kind: callable_kind
        })
        self.annotate(node, declared, binding_index=index)
