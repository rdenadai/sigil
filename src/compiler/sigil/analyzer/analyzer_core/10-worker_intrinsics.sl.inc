    fn register_worker(self, anchor: Token) -> None:
        let worker = self.records.apply_type(self.native_handle('Worker', true, arity=1), ['$T'])
        let sender = self.records.apply_type(self.native_handle('Sender', true, arity=1), ['$T'])
        let receiver = self.records.apply_type(self.native_handle('Receiver', true, arity=1), ['$T'])
        let error_type = self.record_identity('WorkerError')
        let types = GenericParameters()
        types.names.append('T')
        let ends = self.records.apply_type('tuple', [sender, receiver])
        let channel = self.records.apply_type('Result', [ends, error_type])
        let received = self.records.apply_type('Option', ['$T'])
        self.register_std_native(anchor, 'spawn', 'sigil_worker_spawn', [], [], 'none', exported=true)
        self.register_std_native(anchor, 'join', 'sigil_worker_join', ['worker'], [worker],
                                 self.native_task('$T', error_type), exported=true, generics=types)
        self.register_std_native(anchor, 'cancel', 'sigil_worker_cancel', ['worker'], [worker],
                                 'none', exported=true, generics=types)
        self.register_std_native(anchor, 'channel', 'sigil_worker_channel', ['capacity'], ['int32'],
                                 channel, exported=true, generics=types)
        self.register_std_native(anchor, 'send', 'sigil_worker_send', ['sender', 'value'], [sender, '$T'],
                                 self.native_task('none', error_type), exported=true, generics=types)
        self.register_std_native(anchor, 'recv', 'sigil_worker_recv', ['receiver'], [receiver],
                                 self.native_task(received, error_type), exported=true, generics=types)
        self.register_std_native(anchor, 'close', 'sigil_worker_close', ['sender'], [sender],
                                 'none', exported=true, generics=types)
        self.register_std_native(anchor, 'cpu_count', 'sigil_worker_cpu_count', [], [], 'int32', exported=true)

    fn worker_routine(self, entry: Node) -> Option[Signature]:
        if entry.kind == 'Identifier' and entry.children.len() == 0 and self.lookup(entry.value) < 0:
            let slot = self.functions.get(entry.value, -1)
            return slot < 0 ? self.imported_functions.get(entry.value) : self.signatures.get(slot)
        if entry.kind != 'ClassMemberAccess' or entry.children.len() != 1 or self.lookup(entry.value) >= 0:
            return None
        let namespace = entry.value
        let member = entry.children.get(0)
        loop member.kind == 'ClassMemberAccess' and member.children.len() == 1:
            namespace := `{namespace}.{member.value}`
            member := member.children.get(0)
        if member.kind != 'ClassMemberAccess' or member.children.len() != 0:
            return None
        let owner = self.modules.get(self.module_paths.get(namespace, ''))
        if owner is ModuleExports:
            let routine = owner.functions.get(member.value)
            if routine is Signature:
                self.import_signature_types(routine, owner.layouts)
                return routine
        return None

    fn worker_spawn_type(self, node: Node) -> string:
        let guidance = 'Declare a function at the top level of a module and pass its name'
        if node.children.len() == 0:
            self.error(node.token, 'E0330', 'A worker starts with the name of a top-level function', help=guidance)
            return ''
        let entry = node.children.get(0)
        if entry.kind == 'NamedArgument':
            self.error(entry.token, 'E0330', 'The function of a worker is the first argument, without a name',
                       help='Write `worker.spawn(work, ...)`: a name belongs to a parameter of the function')
            return ''
        let routine = self.worker_routine(entry)
        if routine is not Signature or routine.name == 'main' or routine.c_import_name != '' or routine.proof_only or routine.native_intrinsic != '':
            self.error(entry.token, 'E0330', 'A worker starts with the name of a top-level function', help=guidance)
            return ''
        if routine.generics.names.len() != 0 or routine.generator_element != '':
            self.skip(entry.token)
            return ''
        let effects: list[string] = []
        for requirement in routine.effects:
            if requirement != 'Blocking':
                effects.append(requirement)
        if effects.len() != 0:
            effects.sort()
            self.error(entry.token, 'E0331', `Worker entry '{routine.name}' has the effect {', '.join(effects)}`,
                       note='The handlers of the code that starts a worker do not exist in the worker',
                       help='Handle the effect inside the function')
            return ''
        let arguments: list[Node] = []
        for index in 1..node.children.len():
            arguments.append(node.children.get(index))
        let invocation = Node('CallExpression', routine.name, node.token, arguments)
        let entry_signature = Signature(routine.name, routine.token, routine.parameters, routine.parameter_types,
                                 routine.return_type, [], self.empty_generics)
        entry_signature.module_name := routine.module_name
        if self.call_signature(invocation, entry_signature, '') == '':
            return ''
        let error_type = 'sigil_module_3_std_10_concurrent_6_worker___WorkerError'
        let output = routine.asynchronous ? self.records.arguments(routine.return_type).get(0) : routine.return_type
        let result = self.records.arguments(output)
        let given = (self.records.base(output) == 'Result' and result.get(1) in ['sigil_module_3_std_8_language_4_core___Error', error_type] ? result.get(0) : output)
        for kind in [...routine.parameter_types, given]:
            if not self.worker_sendable(kind, node.token):
                return ''
        let callback = self.records.apply_type(`fn:{routine.name}`, [...routine.parameter_types, routine.return_type])
        self.annotate(entry, callback, routine.module_name, routine.name)
        let worker = self.records.apply_type('sigil_module_3_std_10_concurrent_6_worker___Worker', [given])
        return self.records.apply_type('Result', [worker, error_type])
