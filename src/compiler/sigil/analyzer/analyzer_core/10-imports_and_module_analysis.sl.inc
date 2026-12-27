    fn imported_name(self, name: string) -> bool:
        return (self.imported_functions.get(name) is not None or self.imported_values.get(name) is not None or
                self.module_paths.get(name) is not None or self.namespace_paths.contains(name) or self.imported_types.contains(name))

    fn import_conflict(self, name: string) -> bool:
        return self.imported_name(name) or name in ['print', 'input', 'range', 'iter', 'next', 'take', 'skip', 'transform',
                                                   'filter', 'to_list', 'reduce', 'each', 'Ok', 'Err', 'len', 'abs',
                                                   'hash', 'clone', 'reversed', 'min', 'max', 'spawn', 'cancel', 'Stringable']

    fn portable_type(self, kind: string) -> bool:
        let base = self.records.base(kind)
        if (kind == JSON_TYPE or self.classes.get(base) is not None or self.records.native_handles.contains(base) or
            kind == 'cstring' or kind.starts_with('.refined.')):
            return true
        if base in ['array', 'ptr'] and self.records.arguments(kind).len() > 0:
            return self.portable_type(self.records.arguments(kind).get(0))
        if (base in ['Option', 'Result', 'list', 'set', 'map', 'tuple', 'tuple...', 'Entry', 'Iterator', 'Matrix', 'range', 'Task', 'any', 'all', 'Union'] or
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
        for requirements in signature.generics.bounds.values():
            for bound in requirements:
                self.records.import_type(bound, owner)

    fn import_symbol(self, alias: string, item: Node, exported: ModuleExports, address: string) -> None:
        let name = item.value
        let fn_symbol = exported.functions.get(name)
        let binding = exported.values.get(name)
        let record_type = exported.record_types.get(name, '')
        let class_type = exported.class_names.get(name, '')
        let definition = exported.effects.get(name)
        let named_type = exported.named_types.get(name, '')
        if (fn_symbol is None and binding is None and record_type == '' and class_type == '' and named_type == '' and definition is None and
                not exported.other_names.contains(name)):
            if exported.incomplete:
                self.skip(item.token)
            else:
                self.error(item.token, 'E0362', `Unknown symbol '{name}' in module '{address}'`)
            return
        if self.import_conflict(alias):
            self.error(item.token, 'E0360', `Import '{alias}' conflicts with an existing name`)
            return
        if named_type != '':
            self.records.import_named_type(alias, named_type, exported.layouts)
            self.imported_types.add(alias)
        else if fn_symbol is Signature:
            self.import_signature_types(fn_symbol, exported.layouts)
            self.imported_functions.set(alias, fn_symbol)
        else if binding is Binding:
            self.records.import_type(binding.type_name, exported.layouts)
            self.imported_values.set(alias, binding)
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
                    let signature = method.signature
                    self.records.import_type(signature.return_type, exported.layouts)
                    for kind in signature.parameter_types:
                        self.records.import_type(kind, exported.layouts)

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
            let prefix = ''
            for part in address.split('.'):
                prefix := prefix == '' ? part : `{prefix}.{part}`
                if self.import_conflict(prefix) and not self.namespace_paths.contains(prefix) and self.module_paths.get(prefix, '') != prefix:
                    self.error(node.token, 'E0360', `Import '{prefix}' conflicts with an existing name`)
                    return
                if prefix != address:
                    self.namespace_paths.add(prefix)
            self.module_paths.set(address, address)
            self.import_record_namespace(address, exported)

    fn module_member(self, node: Node, expected: string) -> string:
        let path = node.value
        let member = node.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() > 0:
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
                return self.record_static_call(node, access, record_layout, expected)
            if self.module_paths.get(next) is None and not self.namespace_paths.contains(next):
                self.skip(member.token)
                return ''
            path := next
            member := member.children.get(0)
        let address = self.module_paths.get(path, '')
        let exported = self.modules.get(address)
        if exported is ModuleExports:
            if member.kind == 'CallExpression':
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
                    let result = self.call_signature(member, signature, expected)
                    self.annotate(member, result, signature.module_name, signature.name)
                    self.annotate(node, result, signature.module_name, signature.name)
                    return result
            else if member.kind == 'ClassMemberAccess' and member.children.len() == 0:
                let binding = exported.values.get(member.value)
                if binding is Binding:
                    self.records.import_type(binding.type_name, exported.layouts)
                    self.annotate(member, binding.type_name, binding.module_name, binding.name)
                    self.annotate(node, binding.type_name, binding.module_name, binding.name)
                    return binding.type_name
                let declared = exported.functions.get(member.value)
                if declared is Signature and declared.c_import_name != '':
                    self.error(member.token, 'E0337', `C function '{declared.c_import_name}' can only be called directly`,
                               help='Write a function that calls it in an unsafe: block, and use that function as the value')
                    return ''
                if declared is Signature and declared.generics.names.len() == 0 and declared.name != 'main':
                    for kind in declared.parameter_types:
                        self.records.import_type(kind, exported.layouts)
                    self.records.import_type(declared.return_type, exported.layouts)
                    return self.named_function_value(node, declared)
            if not exported.incomplete and not exported.other_names.contains(member.value) and exported.functions.get(member.value) is None and exported.values.get(member.value) is None and exported.record_types.get(member.value) is None and exported.class_names.get(member.value) is None:
                self.error(member.token, 'E0362', `Unknown member '{member.value}' on module '{address}'`)
                return ''
        self.skip(member.token)
        return ''

    fn publish_pattern(self, pattern: Node) -> None:
        if pattern.kind in ['IdentifierPattern', 'RestPattern', 'ShorthandPattern']:
            if pattern.value != '_':
                self.publish(pattern.value, pattern.token)
            return
        for child in pattern.children:
            self.publish_pattern(child)

    fn publish(self, name: string, token: Token) -> None:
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
        if self.module_name == 'std.language.weak':
            self.register_weak(anchor)
            return
        if self.module_name == 'std.system.process':
            self.register_process(anchor)
            return
        if self.module_name == 'std.network.net':
            self.register_network(anchor)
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
            return
        if self.module_name == 'std.chrono.time':
            self.register_time(anchor)
            return
        if self.module_name == 'std.chrono.date.zones':
            let bytes = self.records.apply_type('list', ['byte'])
            self.register_std_native(anchor, 'zone_file', 'sigil_clock_zone_file', ['path'], ['string'], bytes)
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
            self.register_intrinsic(signature, entry.implementation)

    fn register_encoders(self, anchor: Token) -> None:
        let bytes = self.records.apply_type('list', ['byte'])
        let bytes_result = self.records.apply_type('Result', [bytes, 'int64'])
        let text_result = self.records.apply_type('Result', ['string', 'int64'])
        self.register_encoder(anchor, 'utf8', 'sigil_string_encode_utf8', ['text'], ['string'], bytes)
        self.register_encoder(anchor, 'from_utf8_lossy', 'sigil_string_decode_utf8', ['data'], [bytes], 'string')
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
        self.functions.set(signature.name, self.signatures.len())
        self.signatures.append(signature)
        if exported:
            self.exports.functions.set(signature.name, signature)

    pub fn install_prelude(self, catalog: map[string, Node]) -> None:
        self.records.prelude := catalog
        for source_name in ['Error', 'Stringable']:
            let entry = catalog.get(source_name)
            if entry is Node:
                let name = `sigil_module_3_std_8_language_4_core___{source_name}`
                self.records.declare_protocol(name, entry.token, self.empty_generics, source_name)
                let layout = self.records.protocol_layout(name)
                if layout is RecordLayout:
                    self.define_protocol(entry, layout)
        for source_name in ['Equatable', 'Hashable']:
            let entry = catalog.get(source_name)
            if entry is Node:
                let canonical = source_name == 'Equatable' ? CORE_EQUATABLE : CORE_HASHABLE
                self.records.declare_protocol(canonical, entry.token, self.empty_generics)
                let layout = self.records.protocol_layout(canonical)
                if layout is RecordLayout:
                    layout.source_name := source_name
                    self.define_protocol(entry, layout)
        for source_name in ['Default', 'Parsable', 'Bounded', 'Closeable']:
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
                self.define_record(pipeline, layout)

    fn purity_annotations_needed(self, nodes: list[Node]) -> bool:
        if self.module_name != '$entry':
            return self.module_name != ''
        for parsed in nodes:
            let node = self.unwrap_derived(parsed)
            let declaration = node.kind == 'ExportDeclaration' and node.value == 'declaration' ? node.children.get(0) : node
            if declaration.kind == 'RefinementDeclaration':
                return true
            if declaration.kind == 'TestDeclaration' and declaration.children.len() > 1:
                return true
            if self.has_contract_clause(declaration):
                return true
            if self.has_pure_signature(declaration):
                return true
            if declaration.kind == 'ClassDeclaration':
                for part in declaration.children:
                    let method = part.kind == 'FinishingMethod' ? part.children.get(0) : part
                    if method.kind == 'ClassMethod' and self.has_pure_signature(method.children.get(1)):
                        return true
        return false

    fn has_pure_signature(self, node: Node) -> bool:
        if node.kind != 'FunctionDeclaration' or node.children.len() < 5 or node.children.get(0).kind != 'Parameters':
            return false
        if node.children.get(0).value in ['+pure+', 'async+pure+']:
            return true
        let effects = node.children.get(4)
        return effects.value == 'explicit' and effects.children.len() == 0

    fn publish_purity(self) -> None:
        if not self.capture_purity and not self.capture_types:
            return
        for signature in self.signatures:
            self.exports.proof_functions.set(signature.name, signature)
        self.exports.proof_bindings := self.bindings
        self.exports.proof_annotations := self.annotations

    fn initial_purity(self, signature: Signature, scope: string, fields: map[string, string]) -> Option[PurityFailure]:
        return prove_pure(signature, scope, fields, self.signatures, self.functions, self.bindings,
                          self.records, self.module_name, self.text_evaluations)

    pub fn can_mark_pure(self, signature: Signature, scope: string, fields: map[string, string]) -> bool:
        if (signature.pure or signature.asynchronous or signature.blocking or signature.effects.len() != 0 or
            signature.generator_element != '' or signature.native_intrinsic != '' or signature.finish_parameter != ''):
            return false
        let proof = self.initial_purity(signature, scope, fields)
        if proof is not PurityFailure:
            return true
        return proof.description == '' and prove_local_purity(signature, self.module_name, self.exports, self.modules) is None

    fn check_purity(self, signature: Signature, scope: string, fields: map[string, string], owner: string = '') -> None:
        let original = self.initial_purity(signature, scope, fields)
        if original is not PurityFailure:
            return
        let failure = original.description == '' ? prove_local_purity(signature, self.module_name, self.exports, self.modules, owner=owner) : original
        if failure is PurityFailure:
            if failure.description == '':
                self.skip(original.token)
            else if failure.code == 'E0391':
                self.error(failure.token, failure.code, `'{signature.name}' is declared pure but {failure.description}`,
                           note=failure.note, help='Change a copy that has a name of its own, or finish the changes of a new object before you store it, or drop `pure`')
            else:
                self.error(failure.token, 'E0390', `'{signature.name}' is declared pure but {failure.description}`,
                           note=failure.note, help='Remove the statement, or drop `pure`')

    fn check_purity_promises(self) -> None:
        for signature in self.signatures:
            if signature.pure and signature.native_intrinsic == '':
                self.check_purity(signature, signature.name, {})
        for layout in self.class_order:
            let fields: map[string, string] = {}
            for name in layout.fields.keys():
                let field = layout.fields.get(name)
                if field is ClassField:
                    fields.set(name, field.kind)
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is not ClassMethod:
                    continue
                if name != 'new':
                    let inherited = self.find_class_owner(layout, name, true, inherited=true)
                    if inherited is ClassLayout:
                        let base = inherited.methods.get(name)
                        if base is ClassMethod and base.signature.pure and not method.signature.pure:
                            self.skip(method.node.token)
                            continue
                if method.signature.pure and not method.is_abstract:
                    self.check_purity(method.signature, `{layout.node.value}.{name}`, fields, owner=layout.name)

    fn strip_finishes(self, node: Node) -> Node:
        if node.kind == 'ClassDeclaration':
            let contents: list[Node] = []
            for item in node.children:
                if item.kind == 'FinishingMethod':
                    let member = item.children.get(0)
                    let modifiers = member.children.get(0)
                    let function_node = member.children.get(1)
                    contents.append(Node(member.kind, member.value, member.token,
                                         [modifiers, function_node, Node('FinishingReceiver', '', item.token, [])]))
                else:
                    contents.append(item)
            return Node(node.kind, node.value, node.token, contents)
        if node.kind != 'FinishesAttribute':
            return node
        let subject = node.children.get(1)
        if subject.kind == 'ExportDeclaration':
            self.skip(node.token)
            return node
        self.finish_parameters.set(subject.value, node.children.get(0).children.get(0).value)
        return subject

    fn check_owned_body(self, signature: Signature, scope: string) -> None:
        let result = analyze_owned_body(signature, self.bindings, self.signatures, self.records, scope,
                                        not self.imported_name('clone') and self.lookup('clone') < 0, self.class_memberships)
        let issue = result.issue
        let unsupported = result.unsupported
        if issue is AnalysisIssue:
            self.errors.append(issue)
        else if unsupported is Token:
            self.skip(unsupported)
        for issue in result.additional:
            self.errors.append(issue)

    fn check_owned_bodies(self) -> None:
        for signature in self.signatures:
            self.check_owned_body(signature, signature.name)
        for layout in self.class_order:
            for name in layout.methods.keys():
                let method = layout.methods.get(name)
                if method is ClassMethod:
                    self.check_owned_body(method.signature, `{layout.node.value}.{name}`)

    fn check_class_collection_fields(self, layout: ClassLayout) -> None:
        for member in layout.node.children:
            if member.kind == 'ClassAttribute' and member.children.get(0).kind == 'TypeAnnotation':
                let field = layout.fields.get(member.value)
                if field is ClassField:
                    let _ = self.checked_collection(field.kind, member.children.get(0).token)

    fn check_hash_method(self, layout: ClassLayout) -> None:
        let hash_owner = self.records.root_method(layout.self_kind, 'hash')
        if hash_owner is not ClassLayout or hash_owner.name != layout.name or not self.records.has_core_method(layout.self_kind, 'hash'):
            return
        let hash_method = layout.methods.get('hash')
        if hash_method is not ClassMethod:
            return
        let equality = self.records.root_method(layout.self_kind, 'equals')
        if equality is ClassLayout and self.records.has_core_method(layout.self_kind, 'equals'):
            if equality.name == layout.name:
                return
            let base = equality.node.value
            let name = layout.node.value
            self.error(hash_method.node.token, 'E0377', `Class '{name}' declares 'hash', and '{base}', which declares 'equals', has none`,
                note=`A set of '{base}' would hash an object of '{name}' without this method`,
                help=''.join(['Declare `fn hash(self) -> int64` in ', `'{base}', beside 'equals'`]))
            return
        let name = layout.node.value
        let note = equality is ClassLayout ? `'{equality.node.value}.equals' does not have the signature that the built-in operation calls` : ''
        self.error(hash_method.node.token, 'E0377', `Class '{name}' has 'hash' and no 'equals'`, note=note,
            help='Declare `fn equals(self, other: Self) -> bool` too, or give \'hash\' another name')

    fn check_finish_overrides(self, layout: ClassLayout) -> None:
        for name in layout.methods.keys():
            let method = layout.methods.get(name)
            if method is not ClassMethod or method.signature.finish_parameter == '':
                continue
            let has_parent = false
            let inherited_finisher = false
            for index in 1..layout.order.len():
                let ancestor = self.classes.get(layout.order.get(index))
                if ancestor is ClassLayout:
                    let previous = ancestor.methods.get(name)
                    if previous is ClassMethod:
                        has_parent := true
                        inherited_finisher := inherited_finisher or previous.signature.finish_parameter != ''
            if has_parent and not inherited_finisher:
                self.error(method.node.token, 'E0377', `Override '{name}' has @finishes, and the method that it replaces does not`,
                           help=`Mark '{name}' in the base class; every override then ends the object`)

    fn assert_comparison(self, node: Node) -> string:
        let name = node.value
        let operands: list[Node] = []
        for part in node.children:
            if part.kind != 'SourceEnd':
                operands.append(part)
        if (operands.len() != 2 or operands.get(0).kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments'] or
            operands.get(1).kind in ['NamedArgument', 'SpreadExpression', 'TypeArguments']):
            self.error(node.token, 'E0306', `{name} expects two positional arguments: actual and expected`)
            return ''
        let operator = name == 'assert_eq' ? '==' : '!='
        let token = Token { ...node.token, kind: operator, value: operator }
        let comparison = Node('LogicalExpression', operator, token, operands)
        let result = self.binary_type(comparison)
        if result == '':
            return ''
        if result != 'bool':
            self.error(node.token, 'E0300', `{name} requires operands that compare to bool, got {self.records.shown(result)}`)
            return ''
        self.annotate(node, 'none', '@assert-comparison', operator)
        return 'none'

    fn assertion_pattern(self, node: Node) -> string:
        if self.lookup(node.value) >= 0 or self.functions.contains(node.value) or self.imported_functions.contains(node.value):
            self.error(node.token, 'E0360', 'assert_matches is a builtin that takes a pattern; rename the program\'s function')
            return ''
        let kind = self.expression_type(node.children.get(0))
        if kind == '':
            return ''
        let old = self.asserting_pattern
        self.asserting_pattern := true
        let valid = self.check_pattern(node.children.get(1), kind, PatternBindings())
        self.asserting_pattern := old
        return valid ? 'none' : ''

    fn missing_test_generator(self, kind: string) -> string:
        if kind.starts_with('.refined.'):
            return self.missing_test_generator(refinement_storage(kind)) == '' ? '' : kind
        if kind == JSON_TYPE:
            return kind
        if kind in ['none', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']:
            return ''
        let family = self.records.base(kind)
        if family not in ['array', 'list', 'map', 'set', 'tuple', 'tuple...', 'Option', 'Result', 'Union']:
            return kind
        let parts = self.records.arguments(kind)
        for index in 0..(family == 'array' ? 1 : parts.len()):
            let missing = self.missing_test_generator(parts.get(index))
            if missing != '':
                return missing
        return ''

    fn test_awaits(self, body: list[Node]) -> bool:
        let builtin_spawn = self.functions.get('spawn') is None and self.imported_functions.get('spawn') is None and self.module_names.get('spawn') is None
        let pending: list[Node] = []
        for child in body:
            pending.append(child)
        loop pending.len() > 0:
            let node = pending.pop()
            if node is not Node or node.kind in ['FunctionDeclaration', 'LambdaExpression']:
                continue
            if node.kind == 'AwaitExpression' or builtin_spawn and node.kind == 'CallExpression' and node.value == 'spawn':
                return true
            let children = node.children
            if node.kind == 'ReceiverMember':
                pending.append(children.get(0))
                let selector = children.get(1)
                children := selector.kind == 'CallExpression' ? selector.children : [selector]
            else if node.kind == 'ClassMemberAccess' and children.len() != 0:
                let selector = children.get(0)
                if selector.kind == 'CallExpression':
                    children := selector.children
            for child in children:
                pending.append(child)
        return false

    fn analyze_test(self, declaration: Node) -> None:
        let routine = declaration.children.get(0)
        if self.tests.get(routine.value) is not None:
            self.error(declaration.token, 'E0360', `Duplicate test name '{declaration.value}'`)
            return
        let parameters = routine.children.get(0).children
        let kinds: list[string] = []
        let generators: map[string, Node] = {}
        for index in 1..declaration.children.len():
            let written = declaration.children.get(index)
            generators.set(written.value, written.children.get(0))
        for parameter in parameters:
            let kind = self.annotation(parameter.children.get(0))
            if kind == '':
                return
            let missing = generators.get(parameter.value) is None ? self.missing_test_generator(kind) : ''
            if missing != '':
                let name = parameter.value
                self.error(declaration.token, 'E0396', `Test parameter '{name}' has no builtin generator for '{self.records.shown(missing)}'`,
                    help=''.join([`Name a generator, as in `, '`', `{name}: {self.records.shown(kind)} from values()`, '`',
                        ', where `values` draws with std.language.testing.Draw']))
                return
            kinds.append(kind)
        let body = routine.children.get(2).children
        let asynchronous = self.test_awaits(body)
        let returns = asynchronous ? self.records.apply_type('Task', ['none']) : 'none'
        let signature = Signature(routine.value, declaration.token, parameters, kinds, returns, body, self.empty_generics)
        signature.asynchronous := asynchronous
        self.tests.set(routine.value, self.tests.len())
        self.signatures.append(signature)
        self.function_body(signature)
        if generators.len() > 0:
            self.attach_property_generators(signature, generators)

    pub fn analyze(self, source: list[Node]) -> None:
        self.capture_purity := not self.capture_types and self.purity_annotations_needed(source)
        self.install_standard_intrinsics(source)
        if self.module_name != '':
            self.exports.layouts := self.records
            self.exports.class_catalog := self.classes
        let nodes: list[Node] = []
        let exported: list[Node] = []
        for node in source:
            if self.module_name != '' and node.kind == 'ImportStatement':
                self.import_module(node)
            else if self.module_name == '' or node.kind != 'ModuleDeclaration':
                let declaration = self.unwrap_derived(node)
                if self.module_name != '' and declaration.kind == 'ExportDeclaration' and declaration.value == 'declaration':
                    let subject = self.strip_finishes(declaration.children.get(0))
                    nodes.append(subject)
                    exported.append(subject)
                else:
                    nodes.append(self.strip_finishes(declaration))
        self.install_refinement_error(nodes)
        for node in nodes:
            if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
                if self.records.named_type(node.value) or self.imported_name(node.value):
                    self.error(node.token, 'E0360', `Type '{node.value}' already declared`)
                    return
                self.records.declare_alias(node)
                if node.kind == 'RefinementDeclaration':
                    self.records.declare_refinement(node, self.record_identity(node.value))
        self.register_effect_names(nodes)
        self.declare_classes(nodes)
        self.register_layouts(nodes)
        if self.errors.len() != 0 or self.unsupported is not None:
            return
        for node in nodes:
            if node.kind in ['TypeAliasDeclaration', 'RefinementDeclaration']:
                let resolved = self.records.alias_type(node.value)
                let valid = match resolved:
                    Ok(_) => true
                    Err(issue) => self.annotation_issue(issue) != ''
                if not valid:
                    return
        for node in nodes:
            if node.kind == 'EffectDeclaration':
                self.declare_effect(node)
        for layout in self.class_order:
            self.set_generic_bounds(layout.node.children.get(0), layout.node.token, layout.generics)
        for layout in self.class_order:
            self.resolve_class_order(layout)
        for layout in self.class_order:
            self.declare_class_members(layout)
        let derived: set[string] = {}
        for layout in self.class_order:
            self.install_class_derives(layout, derived)
        for layout in self.class_order:
            self.check_derived_methods(layout)
        for layout in self.class_order:
            self.validate_class(layout)
            self.validate_abstract_methods(layout)
            self.check_inherited_clone(layout)
            self.check_hash_method(layout)
            self.check_class_collection_fields(layout)
            self.check_finish_overrides(layout)
            if self.errors.len() == 0:
                self.validate_abstract_super(layout)
        if self.errors.len() == 0 and self.unsupported is None:
            for layout in self.class_order:
                self.inherit_constructor(layout)
        self.generated_functions := self.refinement_functions(nodes)
        for generated in self.add_record_derives(nodes):
            self.generated_functions.append(generated)
        for generated in self.generated_functions:
            nodes.append(generated)
        for node in nodes:
            if node.kind == 'MainDeclaration' or node.kind == 'FunctionDeclaration':
                self.register(node)
            else if node.kind == 'ExternWrapper':
                self.register_extern(node)
        self.bind_record_derives(nodes)
        self.bind_refinement_functions(nodes)
        if self.errors.len() != 0 or self.unsupported is not None:
            return
        self.enable_recursion_checks()
        self.analyze_record_invariants()
        for layout in self.class_order:
            for field in layout.static_fields.values():
                if field.eager:
                    if field.node.children.get(0).kind != 'TypeAnnotation':
                        self.static_initializer(layout, field)
                    self.report_static_binding(field)
        for item in nodes:
            let node = item.kind == 'ExternWrapper' ? item.children.get(item.children.len() - 1) : item
            if node.kind == 'MainDeclaration' or node.kind == 'FunctionDeclaration':
                self.statics.context := `function:{node.value}`
                self.function_body(self.signatures.get(self.functions.get(node.value, 0)))
                self.statics.context := ''
            else if node.kind == 'ClassDeclaration':
                let layout = self.classes.get(self.records.class_types.get(node.value, ''))
                if layout is ClassLayout:
                    self.class_body(layout)
                else:
                    self.skip(node.token)
            else if self.module_name != '' and node.kind == 'ExportDeclaration' and node.value == 'names':
                for item in node.children:
                    self.publish(item.value, item.token)
            else if node.kind == 'TestDeclaration':
                self.analyze_test(node)
            else if node.kind == 'ClassDeclaration':
                let layout = self.classes.get(self.records.class_types.get(node.value, ''))
                if layout is ClassLayout:
                    self.class_body(layout)
                else:
                    self.skip(node.token)
            else if self.module_name != '' and node.kind == 'ExportDeclaration' and node.value == 'names':
                for item in node.children:
                    self.publish(item.value, item.token)
            else if node.kind == 'EnumDeclaration' and self.records.enum_type(node.value) is None:
                self.skip(node.token)
            else if node.kind != 'RecordDeclaration' and node.kind != 'RefinementDeclaration' and node.kind != 'ProtocolDeclaration' and node.kind != 'EnumDeclaration' and node.kind != 'ExternDeclaration' and node.kind != 'EffectDeclaration':
                let name = `statement:{node.token.line}:{node.token.column}`
                self.statics.roots.append(StaticRoot { name: name, token: node.token })
                self.statics.context := name
                let _ = self.statement(node)
                self.statics.context := ''
        if self.module_name != '':
            for declaration in exported:
                if declaration.kind == 'DestructuringDeclaration':
                    self.publish_pattern(declaration.children.get(1))
                else if declaration.kind == 'ExternWrapper':
                    let subject = declaration.children.get(declaration.children.len() - 1)
                    self.publish(subject.value, subject.token)
                else:
                    self.publish(declaration.value, declaration.token)
        if self.errors.len() == 0 and self.unsupported is None:
            self.validate_constructor_dispatches()
            self.check_measured_cycles()
        if self.errors.len() == 0 and self.unsupported is None:
            for check in self.collection_checks:
                for index in check.checked..check.signature.type_uses.len():
                    let kind = self.records.substitute(check.signature.type_uses.get(index), check.bindings)
                    if self.checked_collection(kind, check.token) == '':
                        break
                for index in check.checked_hashes..check.signature.hash_uses.len():
                    let kind = self.records.substitute(check.signature.hash_uses.get(index), check.bindings)
                    if not self.check_hashed_value(kind, check.token):
                        break
            self.validate_blocking_calls()
            for callback in self.c_callback_references:
                if callback.target.blocking:
                    self.error(callback.token, 'E0351', 'A C callback must be effect-pure, but it has Blocking')
            for signature in self.exports.c_exports.values():
                if signature.blocking:
                    let token = Token { ...signature.token, end_column: 0 }
                    self.error(token, 'E0336', `C export '{signature.name}' must be effect-pure, but it has Blocking`)
            self.validate_annotated_class_prints()
            self.check_owned_bodies()
            if self.module_name != '':
                self.publish_readonly_lists(nodes)
                self.publish_purity()
                self.check_purity_promises()
                self.check_contract_proofs()
                self.check_property_generators()
            self.validate_static_initialization()
            self.report_large_floats()
            for layout in self.records.ordered:
                let path: set[string] = {}
                let recursive = self.records.cycle(layout.name, path)
                if recursive != '':
                    self.error(layout.token, 'E0379', `Recursive record field involving '{recursive}'`)
                    break
        if self.errors.len() == 0:
            for issue in self.open_results:
                self.errors.append(issue)
