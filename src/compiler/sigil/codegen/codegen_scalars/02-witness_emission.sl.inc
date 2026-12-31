    fn emit_protocol_witnesses(self, sections: list[string]) -> Result[None, CodegenError]:
        let boxes: set[string] = {}
        let writers: set[string] = {}
        for witness, binding in self.layouts.witnesses:
            let layout = self.layouts.protocol_layout(binding.requirement)
            let concrete = binding.concrete
            let concrete_record = self.layouts.record_layout(concrete)
            let concrete_class = self.layouts.object_layout(concrete)
            if layout is not LoweredProtocol or (concrete_record is not LoweredRecord and concrete_class is not LoweredClass):
                return Err(CodegenError { message: `Native codegen cannot emit a protocol witness for {concrete} as {binding.requirement}` })
            let tag = self.register_protocol_tag(concrete)
            let equality_tag = tag
            let snapshot = '@.sigil.protocol.share_box'
            let equality = `{witness}.equals`
            let hasher = 'null'
            if concrete_class is LoweredClass:
                snapshot := '@.sigil.class.copy'
                equality_tag := concrete_class.equality_root == '' ? 'null' : class_symbol(concrete_class.equality_root, 'equality_root')
                equality := equality_tag == 'null' ? '@.sigil.class.same_identity' : '@.sigil.class.equal'
                hasher := equality_tag == 'null' ? '@.sigil.class.identity_hash' : '@.sigil.class.hash'
            else if concrete_record is LoweredRecord:
                if boxes.add(concrete):
                    let table = protocol_box_table(concrete)
                    let operations = element_operations(concrete)
                    sections.append(`{table} = private constant [2 x ptr] [ptr @sigil_enum_destroy, ptr @{operations}]`)
                self.emit_boxed_equality(sections, equality, concrete)
                if self.layouts.hashable(concrete, payload=true):
                    hasher := `{witness}.hash`
                    self.emit_boxed_hash(sections, hasher, concrete)
            let entries = [`ptr {tag}`, `ptr {snapshot}`, `ptr {equality}`, `ptr {hasher}`, `ptr {equality_tag}`]
            for method_name in layout.methods:
                let required = layout.source.methods.get(method_name)
                let adapter = `{witness}.method.{encoding.hex(encoding.utf8(method_name))}`
                if required is not ClassMethod or required.is_static:
                    return Err(CodegenError { message: `Native codegen cannot lower protocol method {concrete}.{method_name}` })
                let text_protocol = layout.name == CORE_STRINGABLE or layout.parents.contains(CORE_STRINGABLE)
                let provided_text = (method_name == 'to_string' and required.signature.parameter_types.len() == 0 and
                    required.signature.return_type == 'string' and (concrete_record is LoweredRecord or
                    text_protocol and concrete_class is LoweredClass and concrete_class.method(method_name) is None))
                if provided_text:
                    try self.emit_protocol_text(sections, adapter, concrete, required.node, concrete_record is LoweredRecord)
                    entries.append(`ptr {adapter}`)
                else if concrete_class is LoweredClass:
                    let actual = concrete_class.method(method_name)
                    if actual is not ClassMethod or not self.witness_method_matches(concrete_class, required.signature, actual):
                        return Err(CodegenError { message: `Native codegen cannot lower protocol method {concrete}.{method_name}` })
                    try self.emit_protocol_class_method(sections, adapter, witness, concrete_class,
                                                        required.signature, actual.signature, layout.name, required.node)
                    entries.append(`ptr {adapter}`)
                else if (not user_effects(required.signature) and method_name == 'clone' and
                         required.signature.parameter_types.len() == 0 and required.signature.return_type == '$Self'):
                    self.emit_protocol_record_clone(sections, adapter, witness, layout.name)
                    entries.append(`ptr {adapter}`)
                else if (not user_effects(required.signature) and method_name == 'compare' and
                         required.signature.parameter_types == ['$Self'] and required.signature.return_type == 'int32'):
                    try self.emit_protocol_record_compare(sections, adapter, witness, concrete, required.node)
                    entries.append(`ptr {adapter}`)
                else if not user_effects(required.signature) and method_name == 'equals' and required.signature.parameter_types == ['$Self'] and required.signature.return_type == 'bool':
                    self.emit_protocol_record_equals(sections, adapter, witness, equality)
                    entries.append(`ptr {adapter}`)
                else if not user_effects(required.signature) and method_name == 'hash' and required.signature.parameter_types.len() == 0 and required.signature.return_type == 'int64' and hasher != 'null':
                    entries.append(`ptr {hasher}`)
                else:
                    return Err(CodegenError { message: `Native codegen cannot lower protocol method {concrete}.{method_name}` })
            for field in layout.source.fields:
                let suffix = encoding.hex(encoding.utf8(field.name))
                let read = `{witness}.read.{suffix}`
                let write = `{witness}.write.{suffix}`
                try self.emit_protocol_field(sections, concrete, field, read, write)
                entries.append(`ptr {read}`)
                entries.append(`ptr {write}`)
            for parent in layout.parents:
                let parent_table = protocol_witness_name(parent, concrete)
                entries.append(`ptr {parent_table}`)
            if layout.source.methods.get('to_string') is None:
                let writer = `{tag}.text`
                if writers.add(writer):
                    self.emit_protocol_value_writer(sections, writer, concrete, concrete_record)
                entries.append(`ptr {writer}`)
            sections.append(`{witness} = private constant [{entries.len()} x ptr] [{', '.join(entries)}]`)
        return Ok(None)

    fn emit_protocol_value_writer(self, sections: list[string], writer: string, concrete: string,
                                  record_type: Option[LoweredRecord]) -> None:
        self.lines := []
        self.allocations := []
        if record_type is LoweredRecord:
            if self.supports_protocol_text(concrete, {}):
                let address = self.output('getelementptr { i64, ptr, i64 }, ptr %data, i32 1')
                self.lines.append(`    call void {self.text_printer(concrete)}(ptr {address})`)
            else:
                self.put_text(record_type.source_name)
        else:
            let slot = self.entry_slot('ptr')
            self.lines.append(`    store ptr %data, ptr {slot}`)
            self.write_object_text(slot)
        self.lines.append('    ret void')
        for line in self.defined_function(`internal void {writer}(ptr %data)`, self.lines):
            sections.append(line)
        self.allocations := []

    fn emit_protocol_text(self, sections: list[string], adapter: string, concrete: string,
                          node: Node, boxed: bool) -> Result[None, CodegenError]:
        self.lines := []
        self.allocations := []
        let value = boxed ? self.boxed_record('%data', concrete) : '%data'
        let text = try self.format_text(Operand { kind: concrete, value: value }, node)
        self.lines.append(`    ret ptr {text.value}`)
        for line in self.defined_function(`internal ptr {adapter}(ptr %data)`, self.lines):
            sections.append(line)
        self.allocations := []
        return Ok(None)

    fn witness_method_matches(self, concrete: LoweredClass, required: Signature, method: ClassMethod) -> bool:
        let actual = method.signature
        if (method.is_static or actual.asynchronous != required.asynchronous or actual.generics.names.len() != 0 or
            (user_effects(actual) and not user_effects(required)) or
            actual.return_type != protocol_return_kind(required.return_type, concrete.source.name) or
            actual.parameter_types.len() != required.parameter_types.len()):
            return false
        for index in 0..required.parameter_types.len():
            let expected = required.parameter_types.get(index)
            let given = actual.parameter_types.get(index)
            if given != expected and (expected != '$Self' or not concrete.source.order.contains(given)):
                return false
        return true

    fn emit_protocol_class_method(self, sections: list[string], adapter: string, witness: string, concrete: LoweredClass,
                                  required: Signature, signature: Signature, protocol_kind: string, node: Node) -> Result[None, CodegenError]:
        self.lines := []
        let parameters = ['ptr %data']
        if user_effects(required):
            self.effect_handlers := '%handlers'
            self.effect_signal := '%signal'
            parameters.append('ptr %handlers')
            parameters.append('ptr %signal')
        let arguments: list[Operand] = []
        for index in 0..signature.parameter_types.len():
            let kind = signature.parameter_types.get(index)
            let name = `%p{index}`
            let needs_witness = required.parameter_types.get(index) == '$Self'
            let parameter_type = needs_witness ? PROTOCOL_VALUE : self.layouts.payload_type(kind)
            parameters.append(`{parameter_type} {name}`)
            let data = needs_witness ? self.protocol_self_data(name, witness) : name
            arguments.append(Operand { kind: kind, value: data })
        let effectful = user_effects(signature)
        let callee = (effectful ? method_dispatch_symbol(concrete.source.name, signature.name, [], from_super=false) :
                      self.object_dispatch('%data', concrete.method_slot(signature.name), signature.name))
        let result = self.object_invoke(callee, signature.return_type, arguments, '%data', effectful)
        let kind = protocol_return_kind(required.return_type, protocol_kind)
        let ty = self.layouts.llvm_type(kind)
        let value = ''
        if required.return_type in ['Task[$Self]', 'Task[Option[$Self]]']:
            let factory = `{adapter}.wrap`
            try self.emit_protocol_task(sections, factory, result.kind, task_result(required.return_type), protocol_kind, witness, node)
            value := self.output(`call ptr {factory}(ptr {result.value})`)
            self.release(result)
        else:
            value := self.rebox_protocol_result(result, required.return_type, protocol_kind, witness)
        self.lines.append(kind == 'none' ? '    ret void' : `    ret {ty} {value}`)
        for line in self.defined_function(`internal {ty} {adapter}({', '.join(parameters)})`, self.lines):
            sections.append(line)
        return Ok(None)

    # A concrete task stores a class pointer. A protocol task stores both
    # that pointer and its witness. Keep the task cold and adapt its payload
    # only after await succeeds, using normal task cancellation and cleanup.
    fn emit_protocol_task(self, sections: list[string], factory: string, task: string, declared: string,
                          protocol_kind: string, witness: string, node: Node) -> Result[None, CodegenError]:
        let body = `{factory}.body`
        let entry = `{factory}.enter`
        let drop_frame = `{factory}.drop_frame`
        let drop_value = `{factory}.drop_result`
        let kind = protocol_return_kind(declared, protocol_kind)
        let ty = self.layouts.llvm_type(kind)
        let emitter = self.suspension_emitter(None)
        emitter.returns := kind
        emitter.in_task_body := true
        let ready = try emitter.await_operand(Operand { kind: task, value: '%inner' }, node)
        let boxed = emitter.rebox_protocol_result(ready, declared, protocol_kind, witness)
        emitter.lines.append(`    ret {ty} {boxed}`)
        for line in emitter.defined_function(`internal {ty} {body}(ptr %inner)`, emitter.lines):
            sections.append(line)
        let wrapper = self.suspension_emitter(None)
        wrapper.emit_task_factory(sections, factory, 'ptr %inner', ['ptr'], [task], ['%inner'], '{ ptr }',
                                  entry, drop_frame, drop_value)
        wrapper.emit_task_callbacks(sections, body, entry, drop_frame, drop_value, kind, '{ ptr }', [task])
        return Ok(None)

    fn rebox_protocol_result(self, result: Operand, declared: string, protocol_kind: string, witness: string) -> string:
        if declared == '$Self':
            return self.protocol_pair(protocol_kind, result.value, witness, result.owned).value
        if declared == 'Option[$Self]':
            let actual_type = self.layouts.llvm_type(result.kind)
            let tag = self.output(`extractvalue {actual_type} {result.value}, 0`)
            let data = self.output(`extractvalue {actual_type} {result.value}, 1`)
            let pair = self.protocol_pair(protocol_kind, data, witness, result.owned)
            let payload = self.output(`select i1 {tag}, {PROTOCOL_VALUE} {pair.value}, {PROTOCOL_VALUE} zeroinitializer`)
            let ty = self.layouts.llvm_type(protocol_return_kind(declared, protocol_kind))
            let tagged = self.output(`insertvalue {ty} zeroinitializer, i1 {tag}, 0`)
            return self.output(`insertvalue {ty} {tagged}, {PROTOCOL_VALUE} {payload}, 1`)
        return result.value

    fn protocol_self_data(self, value: string, witness: string) -> string:
        return self.output(`call ptr @.sigil.protocol.require_self({PROTOCOL_VALUE} {value}, ptr {witness})`)

    fn emit_protocol_record_clone(self, sections: list[string], adapter: string, witness: string, kind: string) -> None:
        # Record payloads are frozen. A new protocol value shares the retained box.
        self.lines := []
        let data = self.output('call ptr @.sigil.protocol.share_box(ptr %data, i1 false)')
        let pair = self.protocol_pair(kind, data, witness, true)
        self.lines.append(`    ret {PROTOCOL_VALUE} {pair.value}`)
        for line in self.defined_function(`internal {PROTOCOL_VALUE} {adapter}(ptr %data)`, self.lines):
            sections.append(line)

    fn emit_protocol_record_compare(self, sections: list[string], adapter: string, witness: string, concrete: string,
                                    node: Node) -> Result[None, CodegenError]:
        self.lines := []
        let other = self.protocol_self_data('%other', witness)
        let left = Operand { kind: concrete, value: self.boxed_record('%data', concrete) }
        let right = Operand { kind: concrete, value: self.boxed_record(other, concrete) }
        let result = try self.derived_order(left, right, node)
        self.lines.append(`    ret i32 {result}`)
        for line in self.defined_function(`internal i32 {adapter}(ptr %data, {PROTOCOL_VALUE} %other)`, self.lines):
            sections.append(line)
        return Ok(None)

    fn emit_protocol_record_equals(self, sections: list[string], adapter: string, witness: string, equality: string) -> None:
        self.lines := []
        let other = self.protocol_self_data('%other', witness)
        let result = self.output(`call i1 {equality}(ptr %data, ptr {other})`)
        self.lines.append(`    ret i1 {result}`)
        for line in self.defined_function(`internal i1 {adapter}(ptr %data, {PROTOCOL_VALUE} %other)`, self.lines):
            sections.append(line)

    fn emit_boxed_hash(self, sections: list[string], name: string, concrete: string) -> None:
        self.lines := []
        let value = self.boxed_record('%data', concrete)
        let hashed = self.hash_value(concrete, value)
        self.lines.append(`    ret i64 {hashed}`)
        for line in self.defined_function(`internal i64 {name}(ptr %data)`, self.lines):
            sections.append(line)

    fn emit_boxed_equality(self, sections: list[string], name: string, concrete: string) -> None:
        self.lines := []
        let left = self.boxed_record('%left', concrete)
        let right = self.boxed_record('%right', concrete)
        let equal = self.equal_values(concrete, left, right)
        self.lines.append(`    ret i1 {equal}`)
        for line in self.defined_function(`internal i1 {name}(ptr %left, ptr %right)`, self.lines):
            sections.append(line)

    fn emit_protocol_field(self, sections: list[string], concrete: string, field: RecordField,
                           read: string, write: string) -> Result[None, CodegenError]:
        self.lines := []
        let ty = self.layouts.payload_type(field.kind)
        let object_layout = self.layouts.object_layout(concrete)
        let record_layout = self.layouts.record_layout(concrete)
        let access = ''
        let writable = false
        if object_layout is LoweredClass:
            let index = object_layout.field_index(field.name)
            if index >= 0 and object_layout.fields.get(index).kind == field.kind:
                let data = Operand { kind: concrete, value: '%data' }
                let slot = self.object_field(data, object_layout, index)
                access := self.output(`load {ty}, ptr {slot.address}`)
                writable := field.mutable and not object_layout.fields.get(index).constant
        else if record_layout is LoweredRecord:
            let index = record_layout.field_index(field.name)
            if index >= 0 and record_layout.fields.get(index).kind == field.kind:
                let value = self.boxed_record('%data', concrete)
                access := self.output(`extractvalue {self.layouts.llvm_type(concrete)} {value}, {index}`)
        if access == '':
            return Err(CodegenError { message: `Native codegen cannot lower protocol field {concrete}.{field.name}` })
        self.lines.append(`    ret {ty} {access}`)
        for line in self.defined_function(`internal {ty} {read}(ptr %data)`, self.lines):
            sections.append(line)
        self.lines := []
        if writable and object_layout is LoweredClass:
            let header = self.output('load i64, ptr %data')
            let frozen = self.output(`icmp slt i64 {header}, 0`)
            self.lines.append(`    br i1 {frozen}, label %protocol_frozen, label %protocol_writable`)
            self.lines.append('protocol_frozen:')
            self.lines.append('    call void @sigil_class_refuse_frozen(ptr %filename, i64 %place)')
            self.lines.append('    unreachable')
            self.lines.append('protocol_writable:')
            let data = Operand { kind: concrete, value: '%data' }
            let slot = self.object_field(data, object_layout, object_layout.field_index(field.name))
            self.store_object_field(slot, Operand { kind: field.kind, value: '%written' })
            self.lines.append('    ret void')
        else:
            self.lines.append('    call void @sigil_trap_report(ptr @.protocol_field_write, ptr %filename, i64 %place)')
            self.lines.append('    call void @sigil_stop(i32 -2)')
            self.lines.append('    unreachable')
        let signature = `internal void {write}(ptr %data, {ty} %written, ptr %filename, i64 %place)`
        for line in self.defined_function(signature, self.lines):
            sections.append(line)
        return Ok(None)
