    # A class base is resolved before expression traversal has visited any
    # re-exported modules. Follow only namespaces published by each facade.
    fn imported_base(self, path: string) -> string:
        let parts = path.split('.')
        let prefix = ''
        let address = ''
        for index in 0..(parts.len() - 1):
            let part = parts.get(index)
            prefix := prefix == '' ? part : `{prefix}.{part}`
            let parent = self.modules.get(address)
            address := self.module_paths.get(prefix, '')
            if address == '' and parent is ModuleExports:
                address := parent.namespaces.get(part, '')
        let exported = self.modules.get(address)
        if exported is ModuleExports and address != '':
            return exported.class_names.get(parts.get(parts.len() - 1), '')
        return ''

    fn imported_name(self, name: string) -> bool:
        return (self.imported_functions.get(name) is not None or self.imported_values.get(name) is not None or
                self.module_paths.get(name) is not None or self.namespace_paths.contains(name) or self.imported_types.contains(name))

    fn import_conflict(self, name: string) -> bool:
        return self.imported_name(name) or name == 'Stringable' or self.records.builtin_function(name)

    fn portable_type(self, kind: string) -> bool:
        let base = self.records.base(kind)
        if (kind == JSON_TYPE or self.classes.get(base) is not None or self.records.native_handles.contains(base) or
            kind == 'cstring' or kind.starts_with('.refined.')):
            return true
        if base in ['array', 'ptr'] and self.records.arguments(kind).len() > 0:
            return self.portable_type(self.records.arguments(kind).get(0))
        if (base in ['cfn', 'Option', 'Result', 'list', 'set', 'map', 'tuple', 'tuple...', 'Entry', 'Iterator', 'Matrix', 'range', 'Task', 'any', 'all', 'Union', 'ClassValue'] or
            self.records.contains(kind) or self.records.enum_type(kind) is not None or self.records.protocol_layout(kind) is RecordLayout or
            self.records.is_callable_kind(kind)):
            for argument in self.records.arguments(kind):
                if not self.portable_type(argument):
                    return false
            return true
        return kind in ['none', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'complex', 'string'] or kind.starts_with('$')

    fn import_signature_types(self, signature: Signature, owner: RecordLayouts) -> None:
        self.records.import_type(signature.return_type, owner)
        for kind in signature.parameter_types:
            self.records.import_type(kind, owner)
        # Specialization must be able to substitute types used only in the
        # callee's body, even after an intermediate module reexports it.
        for kind in signature.type_uses:
            self.records.import_type(kind, owner)
        for kind in signature.tuple_copies:
            self.records.import_type(kind, owner)
        for kind in signature.stored_fields:
            self.records.import_type(kind, owner)
        for kind in signature.hash_uses:
            self.records.import_type(kind, owner)
        for (_, element, source) in signature.matrix_sources:
            self.records.import_type(element, owner)
            self.records.import_type(source, owner)
        for (kind, _) in signature.order_uses:
            self.records.import_type(kind, owner)
        for kind in signature.iteration_uses:
            self.records.import_type(kind, owner)
        for requirements in signature.generics.bounds.values():
            for bound in requirements:
                self.records.import_type(bound, owner)

    fn renamed_member_help(self, address: string, name: string) -> string:
        if address == 'std.files.io':
            if name == 'read_file':
                return 'Use io.read_bytes, the new name of read_file'
            if name == 'write_file':
                return 'Use io.write_bytes, the new name of write_file'
        return ''

    fn unknown_module_member(self, address: string, member: Node) -> None:
        self.error(member.token, 'E0362', `Unknown member '{member.value}' on module '{address}'`,
                   help=self.renamed_member_help(address, member.value))

    fn import_symbol(self, alias: string, item: Node, exported: ModuleExports, address: string) -> None:
        let name = item.value
        let template = exported.numeric_templates.get(name)
        let namespace = exported.namespaces.get(name)
        if namespace is string:
            let child = self.modules.get(namespace)
            if self.import_conflict(alias):
                self.error(item.token, 'E0360', `Import '{alias}' conflicts with an existing name`)
                return
            else if child is ModuleExports:
                self.module_paths.set(alias, namespace)
                self.import_class_catalog(child)
                self.import_record_namespace(alias, child)
            else:
                self.skip(item.token)
                return
            if template is Node and child is ModuleExports:
                self.import_numeric_suffix(alias, item, template, exported, address)
            return
        let fn_symbol = exported.functions.get(name)
        let binding = exported.values.get(name)
        let record_type = exported.record_types.get(name, '')
        let class_type = exported.class_names.get(name, '')
        let definition = exported.effects.get(name)
        let named_type = exported.named_types.get(name, '')
        if (fn_symbol is None and binding is None and record_type == '' and class_type == '' and named_type == '' and definition is None and
                not exported.other_names.contains(name)):
            if template is Node:
                self.import_numeric_suffix(alias, item, template, exported, address)
            else if exported.incomplete:
                self.skip(item.token)
            else:
                self.error(item.token, 'E0362', `Unknown symbol '{name}' in module '{address}'`,
                           help=self.renamed_member_help(address, name))
            return
        if self.import_conflict(alias):
            self.error(item.token, 'E0360', `Import '{alias}' conflicts with an existing name`)
            return
        if template is Node:
            self.import_numeric_suffix(alias, item, template, exported, address)
        if named_type != '':
            self.records.import_named_type(alias, named_type, exported.layouts)
            self.imported_types.add(alias)
        else if fn_symbol is Signature:
            self.import_signature_types(fn_symbol, exported.layouts)
            self.imported_functions.set(alias, fn_symbol)
        else if binding is Binding:
            self.records.import_type(binding.type_name, exported.layouts)
            if binding.callable_kind != '':
                self.records.import_type(binding.callable_kind, exported.layouts)
            self.imported_values.set(alias, binding)
            self.module_number_names.add(alias)
            let number = exported.initial_numbers.get(name)
            if number is int64:
                self.module_numbers.set(alias, number)
        else if definition is EffectOperations:
            self.effect_catalog.set(alias, definition)
            self.records.effect_names.set(alias, definition.canonical)
            self.imported_types.add(alias)
            self.import_effect_types(definition, exported.layouts)
        else:
            self.imported_types.add(alias)
            if class_type != '':
                self.records.class_types.set(alias, class_type)
            if record_type != '':
                self.records.import_alias(alias, record_type, exported.layouts)

    fn import_record_namespace(self, alias: string, exported: ModuleExports) -> None:
        for name in exported.named_types.keys():
            self.records.import_named_type(`{alias}.{name}`, exported.named_types.get(name, ''), exported.layouts)
        for name in exported.class_names.keys():
            self.records.class_types.set(`{alias}.{name}`, exported.class_names.get(name, ''))
        for name in exported.record_types.keys():
            self.records.import_alias(`{alias}.{name}`, exported.record_types.get(name, ''), exported.layouts)
        for name, definition in exported.effects:
            self.effect_catalog.set(`{alias}.{name}`, definition)
            self.records.effect_names.set(`{alias}.{name}`, definition.canonical)
            self.import_effect_types(definition, exported.layouts)

    fn import_effect_types(self, definition: EffectOperations, source: RecordLayouts) -> None:
        for operation in definition.operations.values():
            self.records.import_type(operation.return_type, source)
            for kind in operation.parameter_types:
                self.records.import_type(kind, source)

    fn import_class_catalog(self, exported: ModuleExports) -> None:
        for qualified in exported.class_catalog.keys():
            let layout = exported.class_catalog.get(qualified)
            if layout is not ClassLayout or self.classes.get(qualified) is not None:
                continue
            self.classes.set(qualified, layout)
            let ancestors: list[string] = []
            for index in 1..layout.order.len():
                ancestors.append(layout.order.get(index))
            self.records.class_ancestors.set(qualified, ancestors)
            self.records.class_generics.set(qualified, layout.generics)
            self.records.class_layouts.set(qualified, layout)
            self.records.class_bases.set(qualified, layout.base_types)
            for kind in layout.base_types:
                self.records.import_type(kind, exported.layouts)
            self.records.import_type(layout.self_kind, exported.layouts)
            for name in layout.fields.keys():
                let field = layout.fields.get(name)
                if field is ClassField:
                    self.records.import_type(field.kind, exported.layouts)
            for name in layout.static_fields.keys():
                let field = layout.static_fields.get(name)
                if field is ClassField:
                    self.records.import_type(field.kind, exported.layouts)
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is ClassMethod:
                    self.import_signature_types(method.signature, exported.layouts)

    fn import_module(self, node: Node) -> None:
        let address = node.value
        let exported = self.modules.get(address)
        if exported is None or self.module_name == '':
            self.skip(node.token)
            return
        if exported is ModuleExports:
            if exported.incomplete:
                self.skip(node.token)
                return
            self.import_class_catalog(exported)
            for definition in exported.effect_catalog.values():
                self.exports.effect_catalog.set(definition.canonical, definition)
            if node.children.len() > 0 and node.children.get(0).kind == 'ImportedName':
                let initial = self.errors.len()
                for item in node.children:
                    let alias = item.children.len() == 0 ? item.value : item.children.get(0).value
                    self.import_symbol(alias, item, exported, address)
                    if self.errors.len() != initial:
                        break
                return
            if node.children.len() > 0:
                let alias = node.children.get(0).value
                if self.import_conflict(alias):
                    self.error(node.token, 'E0360', `Import '{alias}' conflicts with an existing name`)
                    return
                self.module_paths.set(alias, address)
                self.import_record_namespace(alias, exported)
                return
            if self.register_import_path(node, address):
                self.import_record_namespace(address, exported)

    fn module_member(self, node: Node, expected: string) -> string:
        let path = node.value
        let address = self.module_paths.get(path, '')
        let member = node.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() > 0:
            if member.children.get(0).kind == 'TypeArguments':
                break
            let next = `{path}.{member.value}`
            let layout = self.classes.get(self.records.class_types.get(next, ''))
            if layout is ClassLayout:
                return self.class_namespace(node, member, layout, expected)
            let record_layout = self.records.get(next)
            let access = member.children.get(0)
            let refinement = self.records.named_refinement(next)
            if refinement is RefinementLayout:
                return self.refinement_member(node, access, refinement, expected)
            if record_layout is RecordLayout and record_layout.static_methods.get(access.value) is Signature:
                if access.value == 'default' and member.children.len() == 2 and member.children.get(1).kind == 'TypeArguments':
                    let qualified = Node('ClassMemberAccess', next, member.token, member.children)
                    return self.aggregate_static_member(qualified, expected, origin=node)
                return self.record_static_call(node, access, record_layout, expected)
            # Dotted imports belong to this scope. Only an explicit export
            # makes a child visible through a different alias or facade.
            let parent = self.modules.get(address)
            let child = self.module_paths.get(next, '')
            if child == '' and parent is ModuleExports:
                let stored = parent.values.get(member.value)
                if stored is Binding and member.children.len() == 1:
                    let kind = stored.type_name
                    self.records.import_type(kind, parent.layouts)
                    let owner = self.classes.get(self.records.base(kind))
                    let result = (owner is ClassLayout ?
                        self.class_member(member, owner, access, -1, receiver_kind=kind, expected=expected) :
                        self.value_member(member, kind, access, -1, expected))
                    self.annotate(member, kind, '@module-storage')
                    self.annotate(node, result, stored.module_name, stored.name, variant='@module-chain')
                    return result
                child := parent.namespaces.get(member.value, '')
                # An explicitly re-exported module has its own type
                # namespace, even when the caller also imports it directly.
                let exposed = self.modules.get(child)
                if child != '' and exposed is ModuleExports:
                    self.import_class_catalog(exposed)
                    self.import_record_namespace(next, exposed)
            if child == '' and not self.namespace_paths.contains(next):
                if parent is ModuleExports and (parent.other_names.contains(member.value) or
                        parent.values.get(member.value) is not None or parent.record_types.get(member.value) is not None):
                    self.skip(member.token)
                else:
                    let display = address == '' ? path : address
                    self.unknown_module_member(display, member)
                return ''
            address := child
            path := next
            member := member.children.get(0)
        if address == '' and self.namespace_paths.contains(path):
            self.unknown_module_member(path, member)
            return ''
        let exported = self.modules.get(address)
        if exported is ModuleExports:
            if member.kind == 'CallExpression':
                let refinement = self.records.named_refinement(`{path}.{member.value}`)
                if refinement is RefinementLayout:
                    return self.refinement_cast(member, refinement, node)
                let alias = exported.named_types.get(member.value, '')
                let owner = self.classes.get(self.records.base(alias))
                if owner is ClassLayout:
                    return self.construct_class(member, owner, alias, self.alias_arguments(member, alias), origin=node)
                if alias != '':
                    return self.alias_cast(member, alias, node)
                let layout = self.classes.get(exported.class_names.get(member.value, ''))
                if layout is ClassLayout:
                    if layout.module_name == 'std.data.collections.queues' and layout.node.value == 'PriorityQueue':
                        return self.construct_class(member, layout, expected, origin=node)
                    let result = self.construct_class(member, layout, expected)
                    self.annotate(node, result, '@new', layout.name)
                    return result
                let signature = exported.functions.get(member.value)
                if signature is Signature:
                    self.import_signature_types(signature, exported.layouts)
                    self.track_blocking_call(member, signature)
                    let result = self.call_signature(member, signature, expected, origin=signature.proof_only ? node : None)
                    self.annotate(member, result, signature.module_name, signature.name)
                    self.annotate(node, result, signature.module_name, signature.name)
                    return result
                # A callable kept in a module member is called like a function.
                let value = exported.values.get(member.value)
                if value is Binding:
                    let kind = value.callable_kind != '' ? value.callable_kind : value.type_name
                    self.records.import_type(kind, exported.layouts)
                    if self.records.junction(kind):
                        let result = self.indexed_junction_field(member, kind)
                        if result != '':
                            let source = member.children.get(member.children.len() - 1)
                            self.annotate(source, kind, value.module_name, value.name)
                            self.annotate(node, result, '@module-indexed-junction')
                        return result
                    if self.records.is_callable_kind(kind):
                        let arguments: list[Node] = []
                        if not self.callable_operands(member, arguments):
                            return ''
                        let indices: list[string] = []
                        let expanded = Node(member.kind, member.value, member.token, arguments)
                        let result = self.check_callable_arguments(expanded, kind, value.callable_required, indices)
                        if result != '' and value.mutable and arguments.len() < self.records.arguments(kind).len() - 1:
                            self.note_callable_default(member.token, -1, value.module_name, value.name)
                        if indices.len() > 0:
                            self.annotate(member, result, '@junction-callable', kind, variant=','.join(indices))
                        else:
                            self.annotate(member, result, value.module_name, value.name)
                        self.annotate(node, result, value.module_name, value.name, variant='@module-call')
                        return result
            else if member.kind == 'ClassMemberAccess' and member.children.len() == 1 and member.children.get(0).kind == 'TypeArguments':
                let declared = exported.functions.get(member.value)
                if declared is Signature and self.reject_worker_value(declared, member):
                    return ''
                if declared is Signature and declared.name != 'main' and declared.c_import_name == '' and declared.native_intrinsic == '':
                    self.import_signature_types(declared, exported.layouts)
                    return self.specialized_function_reference(member, declared, node, expected=expected)
                if (exported.values.get(member.value) is Binding or exported.record_types.get(member.value) is string or
                    exported.class_names.get(member.value) is string or exported.named_types.get(member.value) is string):
                    self.error(member.token, 'E0372', 'Type arguments require a function')
                    return ''
            else if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
                let binding = exported.values.get(member.value)
                if binding is Binding:
                    self.records.import_type(binding.type_name, exported.layouts)
                    self.annotate(member, binding.type_name, binding.module_name, binding.name)
                    self.annotate(node, binding.type_name, binding.module_name, binding.name)
                    return binding.type_name
                let declared = exported.functions.get(member.value)
                if declared is None and self.reject_module_type_value(path, member, exported):
                    return ''
                if declared is Signature and self.reject_worker_value(declared, member):
                    return ''
                if declared is Signature and declared.c_import_name != '':
                    self.error(member.token, 'E0337', `C function '{declared.c_import_name}' can only be called directly`,
                               help='Write a function that calls it in an unsafe: block, and use that function as the value')
                    return ''
                if declared is Signature and declared.generics.names.len() == 0 and declared.name != 'main':
                    for kind in declared.parameter_types:
                        self.records.import_type(kind, exported.layouts)
                    self.records.import_type(declared.return_type, exported.layouts)
                    return self.named_function_value(node, declared, expected)
            if not exported.incomplete and not exported.other_names.contains(member.value) and exported.functions.get(member.value) is None and exported.values.get(member.value) is None and exported.record_types.get(member.value) is None and exported.class_names.get(member.value) is None:
                self.unknown_module_member(address, member)
                return ''
        self.skip(member.token)
        return ''

    fn module_member_assignment(self, node: Node, left: Node) -> string:
        # Walk lexical dotted imports and explicit re-exports just as a read
        # does. Stop at the storage owner, leaving field selectors intact.
        let path = left.value
        let address = self.module_paths.get(path, '')
        let member = left.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            let next = `{path}.{member.value}`
            let parent = self.modules.get(address)
            let child = self.module_paths.get(next, '')
            if child == '' and parent is ModuleExports:
                if parent.values.get(member.value) is Binding:
                    break
                child := parent.namespaces.get(member.value, '')
                let exposed = self.modules.get(child)
                if child != '' and exposed is ModuleExports:
                    self.import_class_catalog(exposed)
                    self.import_record_namespace(next, exposed)
            if child == '' and not self.namespace_paths.contains(next):
                let layout = self.classes.get(self.records.class_types.get(next, ''))
                if layout is ClassLayout:
                    return self.static_assignment(node, left, StaticTarget(layout, member.children.get(0)))
                break
            path := next
            address := child
            member := member.children.get(0)
        let exported = self.modules.get(address)
        if exported is not ModuleExports:
            if address == '' and self.namespace_paths.contains(path):
                self.unknown_module_member(path, member)
            else:
                self.skip(member.token)
            return ''
        let name = member.value
        let binding = exported.values.get(name)
        if binding is not Binding or member.children.len() > 1:
            # Resolve the target first. Missing names and malformed type
            # arguments have their own diagnostics before mutability matters.
            let kind = self.module_member(left, '')
            if kind != '':
                if node.token.kind in ['++', '--']:
                    self.error(node.token, 'E0366', 'Postfix increment requires mutable target')
                else:
                    self.error(left.token, 'E0365', `Cannot assign to non-variable module member '{name}'`)
            return ''
        self.records.import_type(binding.type_name, exported.layouts)
        if binding.callable_kind != '':
            self.records.import_type(binding.callable_kind, exported.layouts)
        if member.children.len() == 1:
            let result = self.nested_field_assignment(node, left, -1, binding.type_name, first=member.children.get(0))
            if result != '':
                self.annotate(member, binding.type_name, '@module-storage')
                self.annotate(left, result, binding.module_name, binding.name, variant='@module-target')
            return result
        return self.imported_assignment(node, left, binding, address, name)

    fn imported_assignment(self, node: Node, left: Node, binding: Binding, address: string, name: string) -> string:
        let direct = left.kind == 'Identifier'
        let postfix = node.token.kind in ['++', '--']
        if not binding.mutable:
            if postfix and self.records.junction(binding.type_name):
                self.error(node.token, 'E0365', 'Postfix increment requires mutable module junction')
                return ''
            let detail = direct ? `Cannot assign to constant variable '{left.value}'` : `Cannot assign to constant module member '{name}'`
            self.error(postfix ? node.token : left.token, 'E0366', postfix ? 'Postfix increment requires mutable target' : detail)
            return ''
        if node.token.kind == '=':
            self.error(node.token, 'E0367', `Cannot initialize an initialized variable with '='`)
            return ''
        self.note_module_write(binding.module_name, binding.name)
        self.annotate(left, binding.type_name, binding.module_name, binding.name)
        if not direct:
            let terminal = left.children.get(0)
            loop terminal.kind == 'ClassMemberAccess' and terminal.children.len() == 1:
                terminal := terminal.children.get(0)
            self.annotate(terminal, binding.type_name, binding.module_name, binding.name)
        if postfix:
            if self.records.junction(binding.type_name):
                return self.unary_result(node, binding.type_name, 0)
            if not numeric_type(binding.type_name) or binding.type_name == 'complex':
                self.error(node.token, 'E0300', 'Postfix increment/decrement requires numeric operand')
                return ''
            return binding.type_name
        let value = node.children.get(1)
        let expected = binding.callable_kind != '' ? binding.callable_kind : binding.type_name
        let actual = self.expression_type(value, expected)
        if actual == '':
            return ''
        if node.token.kind != ':=':
            return self.compound_assignment(node, -1, expected, actual)
        if not self.can_store(expected, actual, value):
            self.error(value.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(expected)}`)
            return ''
        if self.callable_written(binding.type_name):
            let required: int64 = -1
            let target_signature = self.written_callable_target(value)
            if target_signature is Signature:
                required := self.required_arguments(target_signature.parameters)
            let updated = Binding { ...binding, callable_kind: actual, callable_required: required }
            let exported = self.modules.get(address)
            if exported is ModuleExports:
                exported.values.set(name, updated)
            let owner = self.modules.get(binding.module_name)
            if owner is ModuleExports and owner.values.get(binding.name) is Binding:
                owner.values.set(binding.name, updated)
            if direct:
                self.imported_values.set(left.value, updated)
        return binding.type_name

    fn publish_pattern(self, pattern: Node) -> None:
        if pattern.kind in ['IdentifierPattern', 'RestPattern', 'ShorthandPattern']:
            if pattern.value != '_':
                self.publish(pattern.value, pattern.token)
            return
        for child in pattern.children:
            self.publish_pattern(child)

    fn publish(self, name: string, token: Token) -> None:
        let namespace = self.module_paths.get(name)
        if namespace is string:
            self.exports.namespaces.set(name, namespace)
            return
        let definition = self.effect_catalog.get(name)
        if definition is EffectOperations:
            self.exports.effects.set(name, definition)
            return
        if self.records.named_type(name):
            let kind = match self.records.alias_type(name):
                Ok(underlying) => underlying
                Err(issue) => self.annotation_issue(issue)
            if kind != '' and self.portable_type(kind):
                self.exports.named_types.set(name, kind)
            else:
                self.exports.other_names.add(name)
            return
        let local_index = self.module_names.get(name, -1)
        let binding = local_index < 0 ? self.imported_values.get(name) : self.bindings.get(local_index)
        if binding is Binding:
            if self.portable_type(binding.type_name):
                self.exports.values.set(name, binding)
                let number = self.module_numbers.get(name)
                if number is int64 and integer_type(binding.type_name):
                    self.exports.initial_numbers.set(name, number)
            else:
                self.exports.other_names.add(name)
            return
        let index = self.functions.get(name, -1)
        let candidate = index < 0 ? self.imported_functions.get(name) : self.signatures.get(index)
        if candidate is Signature:
            let portable = self.portable_type(candidate.return_type)
            for kind in candidate.parameter_types:
                portable := self.portable_type(kind) and portable
            if portable:
                self.exports.functions.set(name, candidate)
            else:
                self.exports.other_names.add(name)
            return
        let class_type = self.records.class_types.get(name)
        if class_type is string:
            self.exports.class_names.set(name, class_type)
            return
        let layout = self.records.get(name)
        let enumeration = self.records.enum_type(name)
        if layout is RecordLayout and layout.generics.bounds.len() == 0:
            self.exports.record_types.set(name, layout.name)
        else if enumeration is EnumLayout:
            self.exports.record_types.set(name, enumeration.name)
        else if self.records.protocol_layout(name) is RecordLayout:
            self.exports.record_types.set(name, self.records.value_protocol_name(name))
        else if self.imported_types.contains(name) or layout is RecordLayout:
            self.exports.other_names.add(name)
        else if self.unsupported is None and self.errors.len() == 0:
            self.error(token, 'E0361', `Cannot export unknown name '{name}'`)

    fn install_standard_intrinsics(self, nodes: list[Node]) -> None:
        if nodes.len() == 0:
            return
        let anchor = nodes.get(0).token
        if self.module_name == 'std.formats.binary':
            self.register_binary(anchor)
            return
        if self.module_name == 'std.formats.regex':
            self.register_regex(anchor)
            return
        if self.module_name == 'std.formats.json':
            self.records.install_json()
            self.exports.named_types.set('Json', JSON_TYPE)
            return
        if self.module_name == 'std.numbers.matrix':
            self.register_matrix_natives(anchor)
            return
        if self.module_name == 'std.numbers.linalg':
            self.register_linalg_natives(anchor)
            return
        if self.module_name == 'std.numbers.stats':
            let ordered = self.records.apply_type('Matrix', ['float64'])
            self.register_std_native(anchor, 'sorted_quantile', 'sigil_matrix_sorted_quantile', ['ordered', 'part'],
                                     [ordered, 'float64'], 'float64', is_pure=true)
            return
        if self.module_name == 'std.numbers.random':
            self.register_random_natives(anchor)
            return
        if self.module_name == 'std.files.io':
            self.register_file_io(anchor)
            return
        if self.module_name == 'std.files.digest':
            self.register_digest(anchor)
            return
        if self.module_name == 'std.files.gzip':
            self.register_gzip(anchor)
            return
        if self.module_name == 'std.files.archive.shared':
            self.register_archive(anchor)
            return
        if self.module_name == 'std.files.fs':
            self.register_filesystem(anchor)
            return
        if self.module_name == 'std.data.sqlite':
            self.register_sqlite(anchor)
            return
        if self.module_name == 'std.language.testing':
            self.register_std_native(anchor, 'allow_cycles', 'sigil_test_allow_cycles', [], [], 'none', exported=true)
            return
        if self.module_name == 'std.language.weak':
            self.register_weak(anchor)
            return
        if self.module_name == 'std.system.process':
            self.register_process(anchor)
            return
        if self.module_name == 'std.concurrent.worker':
            self.register_worker(anchor)
            return
        if self.module_name == 'std.system.shared':
            self.register_shared_memory(anchor)
            return
        if self.module_name == 'std.network.net':
            self.register_network(anchor)
            return
        if self.module_name in ['std.network.http.wire', 'std.network.http.messages', 'std.network.http.server', 'std.network.http.blocking']:
            self.register_http(anchor)
            return
        if self.module_name == 'std.system.log':
            self.register_std_native(anchor, 'start', 'sigil_log_setup', ['level', 'format', 'file'],
                                     ['int32', 'int32', 'string'], 'none')
            self.register_std_native(anchor, 'lowest_level', 'sigil_log_lowest', [], [], 'int32')
            self.register_std_native(anchor, 'format_number', 'sigil_log_form', [], [], 'int32')
            self.register_std_native(anchor, 'now', 'sigil_log_now', [], [], 'string')
            self.register_std_native(anchor, 'write', 'sigil_log_write', ['line'], ['string'], 'none')
            return
        if self.module_name == 'std.files.path':
            let result = self.records.apply_type('Result', ['string', 'sigil_module_3_std_5_files_2_io___IoError'])
            self.register_std_native(anchor, 'working_dir', 'sigil_fs_current_dir', [], [], result)
            return
        if self.module_name == 'std.system.env':
            let strings = self.records.apply_type('list', ['string'])
            let values = self.records.apply_type('map', ['string', 'string'])
            let maybe = self.records.apply_type('Option', ['string'])
            let parameter = Node('Parameter', 'name', anchor, [Node('TypeAnnotation', 'STRING', anchor, [])])
            self.register_intrinsic(Signature('args', anchor, [], [], strings, [], self.empty_generics), 'sigil_env_args')
            self.register_intrinsic(Signature('get', anchor, [parameter], ['string'], maybe, [], self.empty_generics), 'sigil_env_get')
            self.register_intrinsic(Signature('vars', anchor, [], [], values, [], self.empty_generics), 'sigil_env_vars')
            return
        if self.module_name == 'std.formats.encoding':
            self.register_encoders(anchor)
            return
        if self.module_name == 'std.formats.uuid':
            self.register_std_native(anchor, 'random_bits', 'sigil_entropy_uuid', [], [], 'int64')
            return
        if self.module_name == 'std.formats.csv':
            let bytes = self.records.apply_type('list', ['byte'])
            self.register_std_native(anchor, 'text_between', 'sigil_string_decode_part', ['data', 'start', 'end'],
                                     [bytes, 'int64', 'int64'], 'string', is_pure=true)
            return
        if self.module_name in ['std.data.collections', 'std.data.collections.queues']:
            self.register_std_native(anchor, 'index_error', 'sigil_index_error', ['operation', 'index', 'length'],
                                     ['string', 'int64', 'int64'], 'none', is_pure=true)
            if self.module_name == 'std.data.collections':
                self.register_collection_natives(anchor)
            if self.module_name == 'std.data.collections.queues':
                let generic = GenericParameters()
                generic.names.append('T')
                let ranks = self.records.apply_type('list', ['$T'])
                self.register_std_native(anchor, 'can_heapify', 'sigil_can_heapify', ['ranks'], [ranks], 'bool',
                                         is_pure=true, generics=generic)
            return
        if self.module_name == 'std.chrono.time':
            self.register_time(anchor)
            return
        if self.module_name == 'std.chrono.date.zones':
            let bytes = self.records.apply_type('list', ['byte'])
            self.register_std_native(anchor, 'zone_file', 'sigil_clock_zone_file', ['path'], ['string'], bytes)
            return
        if self.module_name == 'std.concurrent.tasks':
            let generics = GenericParameters()
            generics.names.append('T')
            let work = self.records.apply_type('Task', ['$T'])
            self.register_std_native(anchor, 'run_group', 'sigil_task_run_group', ['work'], [work], 'none', generics=generics)
            self.register_cleanup(anchor, work, generics)
            return
        if self.module_name == 'std.formats.document':
            let generics = GenericParameters()
            generics.names.append('T')
            let parameter = Node('Parameter', 'place', anchor, [Node('TypeAnnotation', 'INT64', anchor, [])])
            let returns = self.records.apply_type('Option', ['$T'])
            let signature = Signature('variant_at', anchor, [parameter], ['int64'], returns, [], generics)
            signature.pure := true
            self.register_intrinsic(signature, 'sigil_enum_variant_at', exported=false)
            return
        if self.module_name != 'std.numbers.math':
            return
        for entry in math_intrinsics():
            let parameters: list[Node] = []
            let kinds: list[string] = []
            for name in entry.parameters:
                parameters.append(Node('Parameter', name, anchor, [Node('TypeAnnotation', 'FLOAT64', anchor, [])]))
                kinds.append('float64')
            let signature = Signature(entry.name, anchor, parameters, kinds, 'float64', [], self.empty_generics)
            # The scalar math registry contains only pure float64 operations.
            signature.pure := true
            self.register_intrinsic(signature, entry.implementation)

    # The barrier of an asynchronous resource scope (SEP-123). Only the
    # injection pass can write these names.
    fn register_cleanup(self, anchor: Token, work: string, generics: GenericParameters) -> None:
        self.register_std_native(anchor, '.drain', 'sigil_task_drain', ['work'], [work], 'none', exported=true,
                                 generics=generics)
        self.register_std_native(anchor, '.shield_begin', 'sigil_task_shield_begin', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.shield_end', 'sigil_task_shield_end', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.cancel_requested', 'sigil_task_cancel_requested', [], [], 'bool',
                                 exported=true)
        self.register_std_native(anchor, '.interrupted', 'sigil_task_interrupted', ['work'], [work], 'bool',
                                 exported=true, generics=generics)
        self.register_std_native(anchor, '.secondary', 'sigil_report_secondary', ['message'], ['string'], 'none',
                                 exported=true)
        self.register_test_scopes(anchor)

    # The resource scopes of a test. Outside a test binary these calls compile to nothing.
    fn register_test_scopes(self, anchor: Token) -> None:
        let release = self.records.apply_type('Callable', ['none'])
        let waited = self.records.apply_type('Callable', [self.records.apply_type('Task', ['none'])])
        self.register_std_native(anchor, '.test_hold', 'sigil_test_scope_hold', ['release'], [release], 'int64',
                                 exported=true)
        self.register_std_native(anchor, '.test_hold_task', 'sigil_test_scope_hold_task', ['release'], [waited],
                                 'int64', exported=true)
        self.register_std_native(anchor, '.test_drop', 'sigil_test_scope_drop', ['scope'], ['int64'], 'none',
                                 exported=true)
        self.register_std_native(anchor, '.test_released', 'sigil_test_scope_released', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.test_begin', 'sigil_test_scope_begin', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.test_body', 'sigil_test_scope_body', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.test_own', 'sigil_test_scope_own', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.test_enter', 'sigil_test_scope_enter', ['name'], ['string'], 'none',
                                 exported=true)
        self.register_std_native(anchor, '.test_leave', 'sigil_test_scope_leave', [], [], 'none', exported=true)
        self.register_std_native(anchor, '.test_mark', 'sigil_test_scope_mark', [], [], 'int64', exported=true)
        self.register_std_native(anchor, '.test_reset', 'sigil_test_scope_reset', ['mark'], ['int64'], 'none',
                                 exported=true)
        self.register_std_native(anchor, '.test_fixture', 'sigil_test_scope_fixture', ['name', 'kind', 'entered', 'line'],
                                 ['string', 'string', 'int64', 'int64'], 'none', exported=true)
        self.register_std_native(anchor, '.test_tasks_open', 'sigil_test_scope_tasks_open', [], [], 'int64',
                                 exported=true)
        self.register_std_native(anchor, '.test_tasks_close', 'sigil_test_scope_tasks_close', ['scope'], ['int64'],
                                 'none', exported=true)

    fn register_encoders(self, anchor: Token) -> None:
        let bytes = self.records.apply_type('list', ['byte'])
        let bytes_result = self.records.apply_type('Result', [bytes, 'int64'])
        let text_result = self.records.apply_type('Result', ['string', 'int64'])
        self.register_encoder(anchor, 'utf8', 'sigil_string_encode_utf8', ['text'], ['string'], bytes)
        self.register_encoder(anchor, 'from_utf8_lossy', 'sigil_string_decode_utf8', ['data'], [bytes], 'string')
        self.register_encoder(anchor, 'utf8_len', 'sigil_string_byte_length', ['text'], ['string'], 'int64')
        self.register_encoder(anchor, 'hex', 'sigil_encoding_hex', ['data'], [bytes], 'string')
        self.register_encoder(anchor, 'hex_bytes', 'sigil_encoding_from_hex', ['text'], ['string'], bytes_result, exported=false)
        self.register_encoder(anchor, 'base64_text', 'sigil_encoding_base64', ['data', 'url'], [bytes, 'bool'], 'string', exported=false)
        self.register_encoder(anchor, 'base64_bytes', 'sigil_encoding_from_base64', ['text', 'url'], ['string', 'bool'], bytes_result, exported=false)
        self.register_encoder(anchor, 'utf8_text', 'sigil_encoding_from_utf8', ['data'], [bytes], text_result, exported=false)

    fn register_encoder(self, anchor: Token, name: string, implementation: string, names: list[string],
                        kinds: list[string], returns: string, exported: bool = true) -> None:
        let parameters: list[Node] = []
        for index in 0..names.len():
            let annotation = Node('TypeAnnotation', kinds.get(index), anchor, [])
            parameters.append(Node('Parameter', names.get(index), anchor, [annotation]))
        let signature = Signature(name, anchor, parameters, kinds, returns, [], self.empty_generics)
        signature.pure := true
        self.register_intrinsic(signature, implementation, exported=exported)

    fn register_intrinsic(self, signature: Signature, implementation: string, exported: bool = true) -> None:
        signature.module_name := self.module_name
        signature.native_intrinsic := implementation
        if implementation in ['sigil_stream_close', 'sigil_listener_stop']:
            signature.finish_parameter := signature.parameters.get(0).value
        self.functions.set(signature.name, self.signatures.len())
        self.signatures.append(signature)
        if exported:
            self.exports.functions.set(signature.name, signature)

    pub fn install_prelude(self, catalog: map[string, Node]) -> None:
        self.records.prelude := catalog
        let error_entry = catalog.get('Error')
        if error_entry is Node:
            let name = 'sigil_module_3_std_8_language_4_core___Error'
            self.records.declare_protocol(name, error_entry.token, self.empty_generics, 'Error')
            let layout = self.records.protocol_layout(name)
            if layout is RecordLayout:
                self.define_protocol(error_entry, layout)
        for source_name in ['Equatable', 'Hashable', 'Stringable', 'Cloneable', 'Comparable', 'Addable', 'Subtractable', 'Multipliable', 'Divisible', 'Negatable']:
            let entry = catalog.get(source_name)
            if entry is Node:
                let canonical = match source_name:
                    'Equatable' => CORE_EQUATABLE
                    'Hashable' => CORE_HASHABLE
                    'Stringable' => CORE_STRINGABLE
                    _ => `sigil_module_3_std_8_language_4_core___{source_name}`
                self.records.declare_protocol(canonical, entry.token, self.empty_generics)
                let layout = self.records.protocol_layout(canonical)
                if layout is RecordLayout:
                    layout.source_name := source_name
                    self.define_protocol(entry, layout)
        for source_name in ['Default', 'Parsable', 'Bounded', 'Closeable', 'Sized', 'Iterable', 'Reversible', 'Container', 'Indexable', 'Collection', 'Sequence']:
            let entry = catalog.get(source_name)
            if entry is Node:
                let canonical = `sigil_module_3_std_8_language_4_core___{source_name}`
                let parameters = self.generic_names(entry.children.get(0), entry.token)
                self.records.declare_protocol(source_name, entry.token, parameters, qualified=canonical)
                let layout = self.records.protocol_layout(canonical)
                if layout is RecordLayout:
                    self.define_protocol(entry, layout)
        let pipeline = catalog.get('PipelineError')
        if pipeline is Node:
            let name = 'sigil_module_3_std_8_language_4_core___PipelineError'
            self.records.declare(name, pipeline.token, self.empty_generics)
            let layout = self.records.get(name)
            if layout is RecordLayout:
                # Keep the canonical lookup key private without exposing the
                # qualified symbol in printed values or protocol witnesses.
                layout.source_name := pipeline.value
                self.define_record(pipeline, layout)
