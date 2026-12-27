    fn await_task(self, node: Node) -> Result[Operand, CodegenError]:
        let task = try self.expression(node.children.get(0))
        let kind = task_result(task.kind)
        if kind == '':
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let owned = Operand { ...task, value: self.retain(task), owned: true }
        self.hold_temporary(owned)
        let slot = self.entry_slot('ptr')
        self.native_declarations.set('sigil_task_await', 'declare i8 @sigil_task_await(ptr, ptr)')
        let status = self.output(`call i8 @sigil_task_await(ptr {owned.value}, ptr {slot})`)
        let cancelled = self.output(`icmp ne i8 {status}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {cancelled}, label %await_cancel{label}, label %await_ready{label}`)
        self.lines.append(`await_cancel{label}:`)
        self.release_function_values()
        self.lines.append(self.returns == 'none' ? '    ret void' : `    ret {self.layouts.llvm_type(self.returns)} zeroinitializer`)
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
        try self.lower_body(signature)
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
        self.emit_task_factory(sections, factory, joined, fields, kinds, names, frame_type, entry, drop_frame, drop_value)
        self.emit_task_callbacks(sections, body, entry, drop_frame, drop_value, kind, frame_type, kinds)
        if root:
            try self.emit_async_entry(sections, factory, kind, initialize_environment, initializers)
        return Ok(sections)

    fn task_storage(self, ty: string) -> string:
        let end = self.output(`getelementptr {ty}, ptr null, i32 1`)
        let size = self.output(`ptrtoint ptr {end} to i64`)
        let pointer = self.output(`call ptr @calloc(i64 1, i64 {size})`)
        let missing = self.output(`icmp eq ptr {pointer}, null`)
        let label = self.next_label()
        self.lines.append(`    br i1 {missing}, label %task_alloc_failed{label}, label %task_alloc_ready{label}`)
        self.lines.append(`task_alloc_failed{label}:`)
        self.lines.append('    call void @sigil_out_of_memory()')
        self.lines.append('    unreachable')
        self.lines.append(`task_alloc_ready{label}:`)
        return pointer

    fn emit_task_factory(self, sections: list[string], factory: string, parameters: string, fields: list[string],
                         kinds: list[string], names: list[string], frame_type: string,
                         entry: string, drop_frame: string, drop_value: string) -> None:
        self.lines := []
        let frame = fields.len() == 0 ? 'null' : self.task_storage(frame_type)
        for index in 0..fields.len():
            let field = self.output(`getelementptr {frame_type}, ptr {frame}, i32 0, i32 {index}`)
            let value = self.retain(Operand { kind: kinds.get(index), value: names.get(index) })
            self.lines.append(`    store {fields.get(index)} {value}, ptr {field}`)
        self.native_declarations.set('sigil_task_new', 'declare ptr @sigil_task_new(ptr, ptr, ptr, ptr)')
        let release_frame = fields.len() == 0 ? 'null' : drop_frame
        let task = self.output(`call ptr @sigil_task_new(ptr {entry}, ptr {frame}, ptr {release_frame}, ptr {drop_value})`)
        self.lines.append(`    ret ptr {task}`)
        for line in self.defined_function(`ptr {factory}({parameters})`, self.lines):
            sections.append(line)

    fn task_frame_arguments(self, frame_type: string, kinds: list[string], release: bool) -> list[string]:
        let arguments: list[string] = []
        for index in 0..kinds.len():
            let kind = kinds.get(index)
            let ty = self.layouts.payload_type(kind)
            let address = self.output(`getelementptr {frame_type}, ptr %frame, i32 0, i32 {index}`)
            let value = self.output(`load {ty}, ptr {address}`)
            if release:
                self.track_value(Operand { kind: kind, value: value }, false)
            else:
                arguments.append(`{ty} {value}`)
        return arguments

    fn emit_task_callbacks(self, sections: list[string], body: string, entry: string, drop_frame: string,
                           drop_value: string, kind: string, frame_type: string, kinds: list[string]) -> None:
        self.lines := []
        let arguments = self.task_frame_arguments(frame_type, kinds, false)
        let ty = self.layouts.llvm_type(kind)
        let call = `call {ty} {body}({', '.join(arguments)})`
        if kind == 'none':
            self.lines.append(`    {call}`)
            self.lines.append('    ret ptr null')
        else:
            let result = self.output(call)
            let boxed = self.task_storage(ty)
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
