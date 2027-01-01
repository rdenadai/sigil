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
        return self.imported_name(name) or name == 'Stringable' or self.records.builtin_function(name) and not self.records.shadowable_builtin(name)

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
