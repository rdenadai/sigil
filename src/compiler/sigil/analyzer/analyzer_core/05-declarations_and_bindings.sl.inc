    fn register_layouts(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind == 'EnumDeclaration':
                self.register_enum(node)
                continue
            if node.kind != 'RecordDeclaration' and node.kind != 'ProtocolDeclaration':
                continue
            let generics = self.generic_names(node.children.get(0), node.token)
            if node.kind == 'RecordDeclaration':
                if self.records.named_type(node.value) or self.records.contains(node.value) or self.records.enum_type(node.value) is not None or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Record '{node.value}' already declared`)
                    return
                self.records.declare(node.value, node.token, generics, self.record_identity(node.value))
                if self.c_records.contains(node.value):
                    let layout = self.records.get(node.value)
                    if layout is RecordLayout:
                        layout.c_layout := true
            else:
                if self.records.protocol_layout(node.value) is not None:
                    self.skip(node.token)
                    return
                let canonical = self.record_identity(node.value)
                self.records.declare_protocol(node.value, node.token, generics, qualified=canonical)
                self.protocol_nodes.set(canonical, node)
        for node in nodes:
            if node.kind == 'ProtocolDeclaration':
                let required_layout = self.records.protocol_layout(node.value)
                if required_layout is RecordLayout:
                    self.define_protocol(node, required_layout)
            else if node.kind == 'RecordDeclaration':
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    self.set_generic_bounds(node.children.get(0), node.token, layout.generics)
        for node in nodes:
            if node.kind == 'RecordDeclaration':
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    self.define_record(node, layout)
            else if node.kind == 'EnumDeclaration' and node.children.len() != 0:
                let enumeration = self.records.enum_type(node.value)
                if enumeration is EnumLayout:
                    for index in 1..node.children.len():
                        let variant = node.children.get(index)
                        let layout = self.records.get(variant.value)
                        if layout is RecordLayout:
                            self.define_record(variant, layout)
                            for field in layout.fields:
                                if self.records.growing_enum_field(field.kind, enumeration):
                                    self.error(node.token, 'E0379', `The type of field '{field.name}' of '{variant.value}' has no end`)
                                    return

    fn register_enum(self, node: Node) -> None:
        let header = node.children.get(0)
        for parameter in header.children:
            if parameter.children.len() > 0:
                return
        for index in 1..node.children.len():
            for child in node.children.get(index).children:
                if child.kind == 'VariantResult':
                    return
        if self.records.contains(node.value) or self.records.enum_type(node.value) is not None or self.imported_name(node.value):
            self.error(node.token, 'E0360', `Enum '{node.value}' already declared`)
            return
        let generics = self.generic_names(header, node.token)
        let enumeration = self.records.declare_enum(node.value, self.record_identity(node.value), generics)
        for index in 1..node.children.len():
            let variant = node.children.get(index)
            let parts = variant.value.split('.')
            let name = parts.get(parts.len() - 1)
            if enumeration.records.get(name) is not None:
                self.error(variant.token, 'E0360', `Variant '{variant.value}' already declared`)
                return
            let canonical = self.module_name == '' ? variant.value : `{enumeration.name}::{name}`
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
        for parameter in node.children.get(0).children:
            if parameter.children.len() != 0:
                self.skip(parameter.token)
                return
        let own: set[string] = {}
        for member in node.children:
            if member.kind in ['TypeParameters', 'Parents', 'EmptyMember']:
                continue
            if own.contains(member.value):
                self.skip(member.token)
                return
            own.add(member.value)
            if member.kind == 'ProtocolMethod':
                self.define_requirement(required_layout, member)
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
                    self.skip(member.token)
                    return
            else if required_layout.methods.get(member.value) is not None:
                self.skip(member.token)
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
                    self.skip(token)
                    return
            else if target.methods.get(field.name) is not None:
                self.skip(token)
                return
            else:
                target.add(RecordField { ...field, kind: inherited })
        for name in parent.methods.keys():
            let method = parent.methods.get(name)
            if method is not ClassMethod:
                continue
            if target.field(name) is not None:
                self.skip(token)
                return
            let signature = method.signature
            let parameters: list[string] = []
            for parameter in signature.parameter_types:
                parameters.append(self.records.substitute(parameter, bindings))
            let returns = self.records.substitute(signature.return_type, bindings)
            let substituted = Signature(name, signature.token, signature.parameters, parameters, returns, [], signature.generics)
            substituted.pure := signature.pure
            substituted.blocking := signature.blocking
            substituted.asynchronous := signature.asynchronous
            substituted.effects := signature.effects
            let inherited = ClassMethod(method.node, substituted, is_static=method.is_static, public=true, explicit_self=method.explicit_self)
            let existing = target.methods.get(name)
            if existing is ClassMethod and not self.same_protocol_method(existing, inherited):
                self.skip(token)
                return
            if existing is None or inherited.signature.pure or existing is ClassMethod and existing.signature.blocking and not inherited.signature.blocking:
                target.methods.set(name, inherited)

    fn define_requirement(self, layout: RecordLayout, method: Node) -> None:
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
            self.error(method.token, 'E0374', 'async functions cannot declare effects')
            return
        let required = self.declared_effects(effect_list, protocol_requirement=true)
        if required is not list[string]:
            return
        let blocking = false
        for item in effect_list.children:
            blocking := blocking or item.value == 'Blocking'
        if not static_method and (params.children.len() == 0 or params.children.get(0).value != 'self'):
            self.error(method.token, 'E0386', `Protocol method '{method.value}' must declare 'self' as its first parameter`)
            return
        if layout.field(method.value) is not None:
            self.skip(method.token)
            return
        let scope = GenericParameters()
        for name in layout.generics.names:
            scope.names.append(name)
        scope.names.append('Self')
        let parameters: list[Node] = []
        let kinds: list[string] = []
        for index in (static_method ? 0 : 1)..params.children.len():
            let parameter = params.children.get(index)
            if parameter.children.len() != 1:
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
        let produced = asynchronous ? self.records.apply_type('Task', [output]) : output
        let signature = Signature(method.value, method.token, parameters, kinds, produced, [], self.empty_generics)
        signature.asynchronous := asynchronous
        signature.blocking := blocking
        signature.effects := required
        signature.pure := (not blocking and required.len() == 0 and
                           (params.value in ['+pure+', 'async+pure+'] or effect_list.value == 'explicit'))
        let requirement = ClassMethod(method, signature, is_static=static_method, public=true, explicit_self=not static_method)
        let existing = layout.methods.get(method.value)
        if existing is ClassMethod and not self.same_protocol_method(existing, requirement):
            self.skip(method.token)
        else if existing is None or requirement.signature.pure or existing is ClassMethod and existing.signature.blocking and not blocking:
            layout.methods.set(method.value, requirement)

    fn stored_pointer_error(self, owner: string, kind: string, token: Token) -> None:
        self.error(token, 'E0338', `{owner} of type {kind} stores a C pointer; ptr[T] and cstring cannot be stored in collections, Option, Result, tuples, unions, fields or type arguments`)

    fn declaration(self, node: Node) -> None:
        if node.value == '_' and node.kind == 'VariableDeclaration' and node.children.len() == 1:
            let result = self.expression_type(node.children.get(0))
            if result != '':
                let hidden = `_.{node.token.line}.{node.token.column}`
                self.bind_declaration(node, result, None, binding_name=hidden)
            return
        if node.value == '_' or node.children.len() == 0:
            self.skip(node.token)
            return
        let scoped = self.scope != '' or self.parent_scopes.len() > 0
        let names = scoped ? self.local_names : self.module_names
        if not scoped and (self.records.contains(node.value) or self.records.enum_type(node.value) is not None or self.records.class_types.get(node.value) is not None):
            self.skip(node.token)
            return
        if names.get(node.value, -1) >= 0 or (not scoped and (self.functions.get(node.value, -1) >= 0 or self.imported_name(node.value))):
            self.error(node.token, 'E0360', `Variable '{node.value}' already declared in this scope`)
            return
        let first = node.children.get(0)
        let annotated = first.kind == 'TypeAnnotation'
        let written = annotated ? self.annotation(first) : ''
        if annotated and written == '':
            return
        if annotated and node.children.len() != 2:
            if written in ['int8', 'int32', 'int64', 'float32', 'float64', 'bool', 'byte', 'string']:
                self.bind_declaration(node, written, integer_type(written) ? 0 : None)
                return
            let declared_base = self.records.base(written)
            if declared_base == 'Option' or declared_base == 'Result':
                self.error(node.token, 'E0300', `'{node.value}' needs a value: a name of type {self.records.shown(written)} cannot start without one`)
            else:
                self.skip(first.token)
            return
        let initializer = annotated ? node.children.get(1) : first
        if initializer.kind == 'Identifier' and self.records.is_callable_kind(written) and self.lookup(initializer.value) < 0:
            let position = self.functions.get(initializer.value, -1)
            if position >= 0:
                let candidate = self.signatures.get(position)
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
                    self.error(node.token, 'E0300', `Cannot assign {described} to callable`)
                    return
                self.function_references.append(FunctionReference(candidate, node.token, assignment=true))
        if self.records.base(written) == 'array' and initializer.kind == 'ArrayLiteral':
            let length = self.records.arguments(written).get(1)
            if string(initializer.children.len()) != length:
                self.error(node.token, 'E0380', `Array literal has length {initializer.children.len()}, expected {length}`)
                return
        let first_variant = self.open_variants.len()
        let open_result_start = self.open_results.len()
        let diagnostics = self.errors.len()
        let actual = self.expression_type(initializer, written)
        if (not self.records.c_memory_kind(actual) and self.records.stores_c_pointer(actual) or
            not self.records.c_memory_kind(written) and self.records.stores_c_pointer(written)):
            self.stored_pointer_error('A value', written == '' ? actual : written, node.token)
            return
        if actual == '':
            if self.errors.len() > diagnostics:
                let issue = self.errors.get(diagnostics)
                if initializer.kind == 'HandleExpression' or issue.code in ['E0375', 'E0380']:
                    self.bind_declaration(node, '', None)
            return
        if self.records.has_open_enum(actual):
            if not annotated and first_variant < self.open_variants.len():
                let opened = self.open_variants.get(first_variant)
                self.error(opened.token, 'E0373', `Cannot infer the type of '{node.value}' from a variant`)
            else:
                self.skip(initializer.token)
            self.bind_declaration(node, '', None)
            return
        if self.records.base(written) == 'Option' and self.records.arguments(written).get(0) == 'int8' and signed_integer_literal(initializer) is not None:
            if not self.fits_narrow_literal('int8', initializer):
                return
            actual := 'int8'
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
        if self.records.merges_collection_keys(declared, actual):
            self.error(initializer.token, 'E0300', `Converting {actual} to {declared} can merge different keys`)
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
            self.error(node.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(declared)}`)
        else if declared != actual and self.records.base(declared) == 'Iterator' and self.records.base(actual) == 'Iterator':
            self.annotate(initializer, declared, '@iterator-conversion', actual)
        self.bind_declaration(node, declared, number)
        self.track_receiver_alias(self.bindings.len() - 1, declared, initializer)

    fn bind_declaration(self, node: Node, declared: string, number: Option[int64], immutable_pattern: bool = false, binding_name: string = '') -> None:
        let name = binding_name == '' ? node.value : binding_name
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
        if not immutable and number is not None and scoped:
            self.known_integers.set(index, number ?? 0)
        self.bindings.append(Binding {
            name: name,
            type_name: declared,
            scope: scope,
            token: node.token,
            mutable: not immutable,
            integer_value: immutable ? number : None,
            module_name: scoped ? '' : self.module_name,
            local_name: local_name
        })
        self.annotate(node, declared, binding_index=index)

    fn destructure(self, node: Node) -> None:
        let value = node.children.get(0)
        let pattern = node.children.get(1)
        let pending = [value]
        loop pending.len() != 0:
            let part = pending.pop()
            if part is Node:
                if part.kind == 'AssignmentExpression' or part.kind == 'Identifier' and part.value == 'self':
                    # These sources require snapshots or alias tracking while the aggregate is evaluated.
                    self.skip(part.token)
                    return
                for child in part.children:
                    pending.append(child)
        let kind = self.expression_type(value)
        if kind == '':
            return
        if kind == 'none':
            self.error(node.token, 'E0373', 'Destructuring None requires a concrete type')
            return
        let leaves: list[DestructuredLeaf] = []
        let names: set[string] = {}
        if not self.destructured_leaves(pattern, kind, leaves, names):
            return
        let replacing = node.kind == 'DestructuringAssignment'
        let integers: map[string, int64] = {}
        if not replacing and node.value == 'const' and value.kind == 'ComptimeExpression':
            let computed = self.comptime_values.get(constant_site(value))
            if computed is ConstantValue:
                self.comptime_pattern_integers(pattern, computed, integers)
        let scoped = self.scope != '' or self.parent_scopes.len() > 0
        let occupied = scoped ? self.local_names : self.module_names
        for leaf in leaves:
            let target = leaf.pattern
            let cycle = self.records.frozen_class_cycle(leaf.kind)
            if cycle != '':
                let token = target.kind == 'RestPattern' ? pattern.token : target.token
                self.error(token, 'E0379', `Recursive class field involving '{cycle}'`)
                return
            if replacing:
                let index = self.lookup(target.value)
                if index < 0:
                    self.error(target.token, 'E0361', `Cannot assign to unresolved variable '{target.value}'`)
                    return
                if self.captured_local(index):
                    self.error(target.token, 'E0366', `Cannot assign to captured variable '{target.value}'`)
                    return
                let binding = self.bindings.get(index)
                if not binding.mutable:
                    self.error(target.token, 'E0366', `Cannot assign to constant variable '{target.value}'`)
                    return
                if not self.records.accepts(binding.type_name, leaf.kind):
                    # Assignment may contextualize a numeric literal inside an aggregate.
                    self.skip(target.token)
                    return
                if self.records.merges_collection_keys(binding.type_name, leaf.kind):
                    self.error(target.token, 'E0300', `Converting {leaf.kind} to {binding.type_name} can merge different keys`)
                    return
                let _ = self.known_integers.remove(index)
                let _ = self.narrowed.remove(index)
                self.annotate(target, leaf.kind, binding_index=index)
            else:
                if occupied.get(target.value) is not None:
                    self.error(target.token, 'E0360', `Variable '{target.value}' already declared in this scope`)
                    return
                if not scoped and (self.functions.get(target.value) is not None or self.imported_name(target.value) or
                                  self.records.contains(target.value)):
                    self.skip(target.token)
                    return
                self.bind_declaration(target, leaf.kind, integers.get(target.value), immutable_pattern=node.value == 'const')

    fn comptime_pattern_integers(self, pattern: Node, value: ConstantValue, integers: map[string, int64]) -> None:
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern'] and integer_type(value.kind):
            integers.set(pattern.value, value.number)
        else if pattern.kind == 'TuplePattern' and self.records.base(value.kind) == 'tuple':
            for index in 0..pattern.children.len():
                if index < value.items.len():
                    self.comptime_pattern_integers(pattern.children.get(index), value.items.get(index), integers)
        else if pattern.kind == 'StructPattern':
            for field in pattern.children:
                for index in 0..value.fields.len():
                    if value.fields.get(index) == field.value:
                        self.comptime_pattern_integers(field.children.get(0), value.items.get(index), integers)

    fn destructured_leaves(self, pattern: Node, kind: string, leaves: list[DestructuredLeaf], names: set[string]) -> bool:
        if pattern.kind == 'WildcardPattern' or pattern.value == '_':
            self.annotate(pattern, kind)
            return true
        if pattern.kind in ['IdentifierPattern', 'ShorthandPattern', 'RestPattern']:
            if names.contains(pattern.value):
                self.error(pattern.token, 'E0360', `Pattern name '{pattern.value}' is bound more than once`)
                return false
            if kind == 'none':
                self.skip(pattern.token)
                return false
            names.add(pattern.value)
            leaves.append(DestructuredLeaf(pattern, kind))
            return true
        self.annotate(pattern, kind)
        if pattern.kind == 'TuplePattern':
            return self.destructured_tuple(pattern, kind, leaves, names)
        if pattern.kind == 'StructPattern':
            return self.destructured_record(pattern, kind, leaves, names)
        self.skip(pattern.token)
        return false

    fn destructured_tuple(self, pattern: Node, kind: string, leaves: list[DestructuredLeaf], names: set[string]) -> bool:
        let children = pattern.children
        let count = children.len()
        let rest = count > 0 and children.get(count - 1).kind == 'RestPattern'
        let prefix = rest ? count - 1 : count
        let types = self.records.arguments(kind)
        if self.records.base(kind) == 'tuple...':
            if rest and prefix == 0:
                return self.destructured_leaves(children.get(0), kind, leaves, names)
            if rest and prefix == 1:
                if not self.destructured_leaves(children.get(0), types.get(0), leaves, names):
                    return false
                let tail = self.records.apply_type('Option', [kind])
                return self.destructured_leaves(children.get(1), tail, leaves, names)
            self.error(pattern.token, 'E0376', 'Tuple pattern does not match subject tuple')
            return false
        if self.records.base(kind) not in ['tuple', 'Entry'] or prefix > types.len() or not rest and prefix != types.len():
            self.error(pattern.token, 'E0376', 'Tuple pattern does not match subject tuple')
            return false
        for index in 0..prefix:
            if not self.destructured_leaves(children.get(index), types.get(index), leaves, names):
                return false
        if not rest:
            return true
        let tail: list[string] = []
        for index in prefix..types.len():
            tail.append(types.get(index))
        return self.destructured_leaves(children.get(prefix), self.records.apply_type('tuple', tail), leaves, names)

    fn destructured_record(self, pattern: Node, kind: string, leaves: list[DestructuredLeaf], names: set[string]) -> bool:
        let symbol = self.records.get(kind)
        let written = self.records.get(pattern.value)
        if self.records.contains_class(kind) or self.records.enum_type(kind) is not None:
            self.skip(pattern.token)
            return false
        if symbol is not RecordLayout or written is not RecordLayout or symbol.name != written.name:
            self.error(pattern.token, 'E0376', 'Record pattern does not match subject')
            return false
        let seen: set[string] = {}
        let arguments = self.records.bindings(symbol, kind)
        for field in pattern.children:
            if field.kind == 'RestPattern':
                if field.value == '_':
                    continue
                let target = self.record_rest_type(field, symbol, arguments, seen)
                if target == '' or not self.destructured_leaves(field, target, leaves, names):
                    return false
                continue
            let name = field.value
            if seen.contains(name):
                self.error(field.token, 'E0360', `Record field '{name}' appears more than once`)
                return false
            seen.add(name)
            let member = symbol.field(name)
            if member is not RecordField:
                self.error(field.token, 'E0308', `Unknown record field '{name}'`)
                return false
            if not self.destructured_leaves(field.children.get(0), self.records.substitute(member.kind, arguments), leaves, names):
                return false
        return true

    fn compound_assignment(self, node: Node, index: int64, target: string, actual: string) -> string:
        if target.starts_with('.refined.'):
            return self.refinement_assignment_error(target, node.token)
        let spelling = node.token.kind
        let matrix = self.records.base(target) == 'Matrix'
        if not matrix and (not numeric_type(target) or not numeric_type(actual)):
            self.skip(node.token)
            return ''
        let operation = spelling.slice(0, spelling.len() - 1)
        let token = Token { ...node.token, kind: operation, value: operation }
        let expression = Node('BinaryExpression', operation, token, node.children)
        let result = matrix ? self.matrix_binary(expression, target, actual) : self.scalar_binary(expression, target, actual)
        if result == '':
            return ''
        let truncates = operation == '/' and integer_type(target) and floating_type(result)
        if not truncates and not self.records.accepts(target, result):
            self.error(node.token, 'E0300', `Cannot assign {result} to {target}`)
            return ''
        let _ = self.known_integers.remove(index)
        return target

    fn protocol_assignment(self, node: Node, left: Node, receiver: string, layout: RecordLayout, binding: int64) -> string:
        let member = left.children.get(0)
        if member.children.len() != 0:
            self.skip(left.token)
            return ''
        if not self.bindings.get(binding).mutable:
            self.error(left.token, 'E0366', `Cannot assign through constant variable '{left.value}'`)
            return ''
        let field = layout.field(member.value)
        if field is not RecordField:
            self.error(left.token, 'E0362', `Unknown protocol field '{member.value}'`)
            return ''
        if not field.mutable:
            self.error(left.token, 'E0366', `Cannot assign to constant protocol field '{member.value}'`)
            return ''
        let target = self.records.substitute(field.kind, self.records.bindings(layout, receiver))
        let value = node.children.get(1)
        let actual = self.expression_type(value, target)
        if actual == '':
            return ''
        if node.token.kind not in ['=', ':=']:
            if self.compound_assignment(node, binding, target, actual) == '':
                return ''
        else if not self.can_store(target, actual, value):
            self.error(node.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(target)}`)
            return ''
        self.annotate(member, target)
        self.annotate(left, target, binding_index=binding)
        return target

    fn assignment(self, node: Node) -> string:
        let left = node.children.get(0)
        if self.lambda_depth != 0:
            self.skip(node.token)
            return ''
        if left.kind != 'Identifier':
            let target = self.static_target(left)
            if target is StaticTarget:
                return self.static_assignment(node, left, target)
            if left.kind == 'ClassMemberAccess' and left.children.len() == 1:
                let origin = self.lookup(left.value)
                if origin >= 0:
                    let receiver = self.narrowed.get(origin, self.bindings.get(origin).type_name)
                    if self.records.base(receiver) == 'Entry':
                        self.error(left.token, 'E0365', 'Invalid assignment target')
                        return ''
                    let interface_layout = self.records.protocol_layout(receiver)
                    if interface_layout is RecordLayout:
                        return self.protocol_assignment(node, left, receiver, interface_layout, origin)
                    let layout = self.classes.get(self.records.base(receiver))
                    if layout is ClassLayout:
                        return self.class_assignment(node, left, layout, origin, receiver)
                if origin >= 0 and self.records.contains(self.bindings.get(origin).type_name):
                    let member = left.children.get(0)
                    if member.children.len() == 0:
                        let actual = self.expression_type(node.children.get(1))
                        if actual != '':
                            let layout = self.records.get(self.bindings.get(origin).type_name)
                            if layout is RecordLayout and layout.field(member.value) is not None:
                                self.error(left.token, 'E0366', `Cannot assign to immutable record field '{member.value}'`)
                            else:
                                let _ = self.record_member(self.bindings.get(origin).type_name, member, left.token)
                        return ''
            self.skip(node.token)
            return ''
        let index = self.lookup(left.value)
        if index < 0:
            self.skip(left.token)
            return ''
        if self.captured_local(index):
            self.error(left.token, 'E0366', `Cannot assign to captured variable '{left.value}'`)
            return ''
        let target = self.bindings.get(index)
        self.annotate(left, target.type_name, binding_index=index)
        let value = node.children.get(1)
        let actual = self.expression_type(value, target.type_name)
        if node.token.kind == ':=' and actual != '':
            self.track_receiver_alias(index, target.type_name, value)
        let _ = self.narrowed.remove(index)
        if actual == '':
            return ''
        if not target.mutable:
            self.error(left.token, 'E0366', `Cannot assign to constant variable '{left.value}'`)
            return ''
        if left.value == 'self':
            let owner = self.classes.get(self.current_class)
            let active = self.current_signature
            if owner is ClassLayout and active is Signature:
                let method = owner.methods.get(active.name)
                if method is ClassMethod and not method.explicit_self:
                    self.error(left.token, 'E0366', `Cannot assign to captured variable 'self'`)
                    return ''
        if node.token.kind == '=':
            self.error(node.token, 'E0367', `Cannot initialize an initialized variable with '='`)
            return ''
        if node.token.kind != ':=':
            return self.compound_assignment(node, index, target.type_name, actual)
        if target.type_name == 'int8' and not self.fits_narrow_literal(target.type_name, value, node.token):
            return ''
        if self.records.base(target.type_name) == 'Option' and self.records.arguments(target.type_name).get(0) == 'Unknown':
            if actual == 'none':
                return target.type_name
            if self.parent_scopes.len() > 0:
                self.skip(node.token)
                return ''
            let closed = self.records.base(actual) == 'Option' ? actual : self.records.apply_type('Option', [actual])
            self.bindings.set(index, Binding { ...target, type_name: closed })
            return closed
        if self.records.merges_collection_keys(target.type_name, actual):
            self.error(value.token, 'E0300', `Converting {actual} to {target.type_name} can merge different keys`)
            return ''
        if not self.can_store(target.type_name, actual, value, node.token):
            self.error(node.token, 'E0300', `Cannot assign {actual} to {target.type_name}`)
            return ''
        let number = integer_type(target.type_name) ? self.integer_constant(value) : None
        let _ = self.known_integers.remove(index)
        if number is not None and target.scope != 'module':
            self.known_integers.set(index, number ?? 0)
        return target.type_name

    fn statements(self, nodes: list[Node]) -> bool:
        let exits = false
        for node in nodes:
            let returns = self.statement(node)
            exits := exits or returns
        return exits

    fn enter_scope(self) -> None:
        self.known_integers := {}
        self.parent_scopes.append(LexicalScope(self.local_names))
        self.local_names := {}

    fn leave_scope(self) -> None:
        self.known_integers := {}
        let left = self.parent_scopes.pop()
        match left:
            enclosing: LexicalScope => self.restore_scope(enclosing)
            None => None

    fn scoped_statements(self, body: list[Node]) -> bool:
        self.enter_scope()
        let exits = self.statements(body)
        self.leave_scope()
        return exits

    fn restore_scope(self, enclosing: LexicalScope) -> None:
        self.local_names := enclosing.names

    fn copy_narrowing(self, source: map[int64, string]) -> map[int64, string]:
        let copied: map[int64, string] = {}
        for index in source.keys():
            copied.set(index, source.get(index, ''))
        return copied

    fn common_narrowing(self, outcomes: list[map[int64, string]]) -> map[int64, string]:
        let common: map[int64, string] = {}
        if outcomes.len() == 0:
            return common
        let first = outcomes.get(0)
        for index in first.keys():
            let kind = first.get(index, '')
            let same = true
            for state in outcomes:
                if state.get(index, '') != kind:
                    same := false
                    break
            if same:
                common.set(index, kind)
        return common

    fn apply_condition_facts(self, condition: Node, truth: bool) -> None:
        if condition.kind == 'Parenthesized':
            self.apply_condition_facts(condition.children.get(0), truth)
            return
        if condition.kind == 'UnaryExpression' and condition.token.kind == 'NOT':
            self.apply_condition_facts(condition.children.get(0), not truth)
            return
        if condition.kind == 'LogicalExpression' and ((condition.token.kind == 'AND' and truth) or
                                                      (condition.token.kind == 'OR' and not truth)):
            for part in condition.children:
                self.apply_condition_facts(part, truth)
            return
        let subject = condition
        let selected = ''
        let keep = truth
        if condition.kind == 'TypeTest':
            subject := condition.children.get(0)
            selected := self.annotation(condition.children.get(1))
            keep := truth != (condition.value == 'is not')
        else if condition.token.kind in ['==', '!=', 'IS'] and condition.children.len() == 2:
            let left = condition.children.get(0)
            let right = condition.children.get(1)
            if left.kind == 'NoneLiteral' or right.kind == 'NoneLiteral':
                subject := left.kind == 'NoneLiteral' ? right : left
                selected := 'none'
                keep := truth != (condition.token.kind == '!=' or condition.value == 'is not')
            else if condition.token.kind == 'IS':
                let target = self.named_type_test(right)
                if target is Node:
                    subject := left
                    selected := self.annotation(target)
                    keep := truth != (condition.value == 'is not')
        if subject.kind != 'Identifier' or selected == '':
            return
        let index = self.lookup(subject.value)
        if index < 0:
            return
        let symbol = self.bindings.get(index)
        if symbol.scope == 'module':
            return
        let held = self.narrowed.get(index, symbol.type_name)
        let family = self.records.base(held)
        if self.testable_protocol(held) and keep and selected != 'none':
            self.narrowed.set(index, selected)
            return
        if family not in ['Union', 'Option']:
            return
        if held == JSON_TYPE and selected == 'none' or family == 'Option' and selected == 'none' and keep:
            return
        let wanted = self.records.base(selected) == 'Union' ? self.records.arguments(selected) : [selected]
        let members: list[string] = []
        for member in self.union_members(held):
            if wanted.contains(member) == keep:
                members.append(member)
        let absent = family == 'Option' and wanted.contains('none') == keep
        let narrowed_kind = members.len() == 0 ? absent ? 'none' : '' : members.len() == 1 ? members.get(0) : self.records.union_type(members)
        if absent and members.len() > 0:
            narrowed_kind := self.records.apply_type('Option', [narrowed_kind])
        if narrowed_kind != '':
            self.narrowed.set(index, narrowed_kind)
