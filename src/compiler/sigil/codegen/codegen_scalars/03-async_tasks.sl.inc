    fn spawns_task(self, node: Node) -> bool:
        if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
            return false
        if node.kind == 'CallExpression' and node.value == 'spawn':
            let info = self.kinds.get(key(node.kind, node.token, node.value))
            if info is Annotation and info.reference_module == '@task-builtin':
                return true
        for child in node.children:
            if self.spawns_task(child):
                return true
        return false

    fn close_task_scope(self, scope: string) -> string:
        self.native_declarations.set('sigil_task_scope_close', 'declare i8 @sigil_task_scope_close(ptr, i8)')
        return self.output(`call i8 @sigil_task_scope_close(ptr {scope}, i8 0)`)

    fn await_task(self, node: Node) -> Result[Operand, CodegenError]:
        return self.await_operand(try self.expression(node.children.get(0)), node)

    fn await_operand(self, task: Operand, node: Node) -> Result[Operand, CodegenError]:
        let kind = task_result(task.kind)
        if kind == '':
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let owned = Operand { ...task, value: self.retain(task), owned: true }
        self.hold_temporary(owned)
        let slot = self.entry_slot('ptr')
        # The await of a provider setup (SEP-123) keeps a value that a cancel races.
        let wait = node.value == '.acquire' ? 'sigil_task_acquire' : 'sigil_task_await'
        self.native_declarations.set(wait, `declare i8 @{wait}(ptr, ptr)`)
        let status = self.output(`call i8 @{wait}(ptr {owned.value}, ptr {slot})`)
        let cancelled = self.output(`icmp ne i8 {status}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {cancelled}, label %await_cancel{label}, label %await_ready{label}`)
        self.lines.append(`await_cancel{label}:`)
        let unwinding = ControlExit { payload: Operand { kind: 'none', value: '0' }, task_cancelled: true }
        try self.emit_control_exit(unwinding)
        self.lines.append(`await_ready{label}:`)
        let value = '0'
        if kind != 'none':
            let boxed = self.output(`load ptr, ptr {slot}`)
            let borrowed = self.output(`load {self.layouts.llvm_type(kind)}, ptr {boxed}`)
            value := self.retain(Operand { kind: kind, value: borrowed })
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    fn task_builtin(self, node: Node, operation: string) -> Result[Operand, CodegenError]:
        let value = try self.expression(node.children.get(0))
        let task = Operand { ...value, value: self.retain(value), owned: true }
        let callee = `sigil_task_{operation}`
        self.native_declarations.set(callee, `declare void @{callee}(ptr)`)
        self.lines.append(`    call void @{callee}(ptr {task.value})`)
        if operation == 'spawn':
            return Ok(task)
        self.release(task)
        return Ok(Operand { kind: 'none', value: '0' })

    fn lower_async(self, signature: Signature, initialize_environment: bool, initializers: list[string],
                   receiver: string = '') -> Result[list[string], CodegenError]:
        let root = signature.name == 'main' and self.specialized_label == ''
        let label = self.specialized_label == '' ? symbol(self.scope, signature.name) : self.specialized_label
        let factory = root ? '@.sigil.async_main' : label
        let kind = root ? signature.return_type : task_result(signature.return_type)
        self.returns := kind
        let parameters: list[string] = []
        let kinds: list[string] = []
        let names: list[string] = []
        # The factory checks the caller's measure before scheduling.
        # Each invocation carries its own checked value in its task frame.
        self.measure_group := signature.measure_group
        if self.measure_group != '':
            self.current_measure := '%previous.measure'
            parameters.append('i64 %previous.measure')
            kinds.append('int64')
            names.append('')
        if receiver != '':
            parameters.append('ptr %self')
            kinds.append(receiver)
            names.append('%self')
            self.bind('self', Operand { kind: receiver, value: '%self' })
        for parameter in self.bind_parameters(signature):
            parameters.append(parameter)
        for index in 0..signature.parameter_types.len():
            kinds.append(signature.parameter_types.get(index))
            names.append(`%p{index}`)
        self.in_task_body := true
        try self.lower_body(signature)
        self.in_task_body := false
        let joined = ', '.join(parameters)
        let body = `{factory}.body`
        let result_type = self.layouts.llvm_type(kind)
        let sections = self.defined_function(`internal {result_type} {body}({joined})`, self.lines)
        self.allocations := []
        self.managed_slots := []
        let fields: list[string] = []
        for part in kinds:
            fields.append(self.layouts.payload_type(part))
        let field_types = fields.len() == 0 ? 'i8' : ', '.join(fields)
        let frame_type = `\{ {field_types} \}`
        let entry = `{factory}.enter`
        let drop_frame = `{factory}.drop_frame`
        let drop_value = kind == 'none' ? 'null' : `{factory}.drop_result`
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.substitutions := self.substitutions
        try emitter.factory_preconditions(signature, receiver)
        if self.measure_group != '':
            names.set(0, emitter.current_measure)
        emitter.emit_task_factory(sections, factory, joined, fields, kinds, names, frame_type, entry, drop_frame, drop_value)
        self.emit_task_callbacks(sections, body, entry, drop_frame, drop_value, kind, frame_type, kinds)
        if root:
            try self.emit_async_entry(sections, factory, kind, initialize_environment, initializers)
        return Ok(sections)

    fn define_local_task(self, declared: LocalCallable, closure_kind: string, arguments: list[string], body: string) -> None:
        let signature = declared.signature
        let factory = declared.label
        let frame_types = [closure_kind]
        let fields = [CALLABLE_VALUE]
        let names = ['%environment']
        for index in 0..signature.parameter_types.len():
            let kind = signature.parameter_types.get(index)
            frame_types.append(kind)
            fields.append(self.layouts.payload_type(kind))
            names.append(`%arg{index}`)
        let frame_type = `\{ {', '.join(fields)} \}`
        let entry = `{factory}.enter`
        let drop_frame = `{factory}.drop_frame`
        let kind = task_result(signature.return_type)
        let drop_value = kind == 'none' ? 'null' : `{factory}.drop_result`
        let sections: list[string] = []
        let emitter = ScalarFunction(self.unit, self.signatures, self.constants, self.layouts,
                                     self.element_types, self.native_declarations, self.global_slots)
        emitter.emit_task_factory(sections, factory, ', '.join(arguments), fields, frame_types, names, frame_type,
                                  entry, drop_frame, drop_value, local_closure=true)
        emitter.emit_task_callbacks(sections, body, entry, drop_frame, drop_value, kind, frame_type,
                                    frame_types, local_closure=true)
        self.native_declarations.set(factory.slice(1, factory.len()), '\n'.join(sections))

    fn emit_task_factory(self, sections: list[string], factory: string, parameters: string, fields: list[string],
                         kinds: list[string], names: list[string], frame_type: string,
                         entry: string, drop_frame: string, drop_value: string, local_closure: bool = false) -> None:
        let frame = fields.len() == 0 ? 'null' : self.heap_storage(frame_type)
        for index in 0..fields.len():
            let field = self.output(`getelementptr {frame_type}, ptr {frame}, i32 0, i32 {index}`)
            let kind = kinds.get(index)
            # Borrow the caller's closure environment and retain it while the Task owns the frame.
            let incoming = (local_closure and index == 0 ?
                            self.packed_callable(kind, 'null', names.get(index)).value : names.get(index))
            let value = self.retain(Operand { kind: kind, value: incoming })
            self.lines.append(`    store {fields.get(index)} {value}, ptr {field}`)
        self.native_declarations.set('sigil_task_new', 'declare ptr @sigil_task_new(ptr, ptr, ptr, ptr)')
        let release_frame = fields.len() == 0 ? 'null' : drop_frame
        let task = self.output(`call ptr @sigil_task_new(ptr {entry}, ptr {frame}, ptr {release_frame}, ptr {drop_value})`)
        self.lines.append(`    ret ptr {task}`)
        let linkage = local_closure ? 'internal ' : ''
        for line in self.defined_function(`{linkage}ptr {factory}({parameters})`, self.lines):
            sections.append(line)

    fn task_frame_arguments(self, frame_type: string, kinds: list[string], release: bool, local_closure: bool = false) -> list[string]:
        let arguments: list[string] = []
        for index in 0..kinds.len():
            let kind = kinds.get(index)
            let ty = self.layouts.payload_type(kind)
            let address = self.output(`getelementptr {frame_type}, ptr %frame, i32 0, i32 {index}`)
            let value = self.output(`load {ty}, ptr {address}`)
            if release:
                self.track_value(Operand { kind: kind, value: value }, false)
            else if local_closure and index == 0:
                let environment = self.output(`extractvalue {CALLABLE_VALUE} {value}, 1`)
                arguments.append(`ptr {environment}`)
                arguments.append('ptr null')
                arguments.append('ptr null')
            else:
                arguments.append(`{ty} {value}`)
        return arguments

    fn emit_task_callbacks(self, sections: list[string], body: string, entry: string, drop_frame: string,
                           drop_value: string, kind: string, frame_type: string, kinds: list[string],
                           local_closure: bool = false) -> None:
        self.lines := []
        let arguments = self.task_frame_arguments(frame_type, kinds, false, local_closure=local_closure)
        let ty = self.layouts.llvm_type(kind)
        let call = `call {ty} {body}({', '.join(arguments)})`
        if kind == 'none':
            self.lines.append(`    {call}`)
            self.lines.append('    ret ptr null')
        else:
            let result = self.output(call)
            let boxed = self.heap_storage(ty)
            self.lines.append(`    store {ty} {result}, ptr {boxed}`)
            self.lines.append(`    ret ptr {boxed}`)
        for line in self.defined_function(`internal ptr {entry}(ptr %frame)`, self.lines):
            sections.append(line)
        if kinds.len() > 0:
            self.lines := []
            let _ = self.task_frame_arguments(frame_type, kinds, true)
            self.lines.append('    call void @free(ptr %frame)')
            self.lines.append('    ret void')
            for line in self.defined_function(`internal void {drop_frame}(ptr %frame)`, self.lines):
                sections.append(line)
        if kind != 'none':
            self.lines := []
            let value = self.output(`load {ty}, ptr %boxed`)
            self.track_value(Operand { kind: kind, value: value }, false)
            self.lines.append('    call void @free(ptr %boxed)')
            self.lines.append('    ret void')
            for line in self.defined_function(`internal void {drop_value}(ptr %boxed)`, self.lines):
                sections.append(line)

    fn emit_async_entry(self, sections: list[string], factory: string, kind: string, initialize_environment: bool,
                        initializers: list[string]) -> Result[None, CodegenError]:
        self.lines := []
        self.entry := true
        let parameters = self.initialize_entry(initialize_environment, initializers)
        let task = self.output(`call ptr {factory}()`)
        let owned = Operand { kind: `Task[{kind}]`, value: task, owned: true }
        let slot = self.entry_slot('ptr')
        self.native_declarations.set('sigil_task_run_main', 'declare i8 @sigil_task_run_main(ptr, ptr)')
        self.native_declarations.set('sigil_task_exit_status', 'declare i32 @sigil_task_exit_status(i32)')
        let status = self.output(`call i8 @sigil_task_run_main(ptr {task}, ptr {slot})`)
        let cancelled = self.output(`icmp ne i8 {status}, 0`)
        self.lines.append(`    br i1 {cancelled}, label %main_cancelled, label %main_ready`)
        self.lines.append('main_cancelled:')
        self.release(owned)
        self.release_function_values()
        self.lines.append('    ret i32 1')
        self.lines.append('main_ready:')
        let returned = '0'
        if kind != 'none':
            let boxed = self.output(`load ptr, ptr {slot}`)
            let value = self.output(`load {self.layouts.llvm_type(kind)}, ptr {boxed}`)
            returned := kind == 'int32' ? value : try self.main_result_status(Operand { kind: kind, value: value })
        self.release(owned)
        self.release_function_values()
        let result = self.output(`call i32 @sigil_task_exit_status(i32 {returned})`)
        self.lines.append(`    ret i32 {result}`)
        for line in self.defined_function(`i32 @main({', '.join(parameters)})`, self.lines):
            sections.append(line)
        return Ok(None)
