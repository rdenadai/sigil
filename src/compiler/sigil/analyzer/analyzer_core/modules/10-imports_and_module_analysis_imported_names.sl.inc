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
        if self.module_name == 'std.language.test_tables':
            self.register_typed_natives(anchor)
            let generic = GenericParameters()
            generic.names.append('T')
            let cursor = self.records.apply_type('Iterator', ['$T'])
            self.register_std_native(anchor, 'owners_of', 'sigil_iterator_owners', ['cursor'], [cursor], 'int64',
                                     generics=generic)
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
