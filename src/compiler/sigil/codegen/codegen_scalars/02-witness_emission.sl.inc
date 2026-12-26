    fn emit_protocol_witnesses(self, sections: list[string]) -> Result[None, CodegenError]:
        let boxes: set[string] = {}
        for witness, binding in self.layouts.witnesses:
            let layout = self.layouts.protocols.get(binding.requirement)
            let concrete = binding.concrete
            let concrete_record = self.layouts.record_layout(concrete)
            let concrete_class = self.layouts.object_layout(concrete)
            if layout is not LoweredProtocol or (concrete_record is not LoweredRecord and concrete_class is not LoweredClass):
                return Err(CodegenError { message: `Native codegen cannot emit a protocol witness for {concrete} as {binding.requirement}` })
            let tag = self.register_protocol_tag(concrete)
            let snapshot = '@.sigil.protocol.share_box'
            let equality = `{witness}.equals`
            if concrete_class is LoweredClass:
                snapshot := '@.sigil.class.snapshot'
                equality := concrete_class.defines_equality() ? class_symbol(concrete, 'equals') : '@.sigil.class.same_identity'
            else if concrete_record is LoweredRecord:
                if boxes.add(concrete):
                    let table = protocol_box_table(concrete)
                    let operations = element_operations(concrete)
                    sections.append(`{table} = private constant [2 x ptr] [ptr @sigil_enum_destroy, ptr @{operations}]`)
                self.emit_boxed_equality(sections, equality, concrete)
            let entries = [`ptr {tag}`, `ptr {snapshot}`, `ptr {equality}`]
            for method_name in layout.methods:
                let required = layout.source.methods.get(method_name)
                let actual = concrete_class is LoweredClass ? concrete_class.method(method_name) : None
                if (required is not ClassMethod or actual is not ClassMethod or concrete_class is not LoweredClass or actual.is_static or
                    actual.signature.asynchronous or actual.signature.generics.names.len() != 0 or
                    actual.signature.parameter_types != required.signature.parameter_types or actual.signature.return_type != required.signature.return_type):
                    return Err(CodegenError { message: `Native codegen cannot lower protocol method {concrete}.{method_name}` })
                let adapter = `{witness}.method.{encoding.hex(encoding.utf8(method_name))}`
                self.emit_protocol_class_method(sections, adapter, concrete_class.method_slot(method_name), actual.signature)
                entries.append(`ptr {adapter}`)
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
            sections.append(`{witness} = private constant [{entries.len()} x ptr] [{', '.join(entries)}]`)
        return Ok(None)

    fn emit_protocol_class_method(self, sections: list[string], adapter: string, slot: int64, signature: Signature) -> None:
        self.lines := []
        let parameters = ['ptr %data']
        let arguments: list[Operand] = []
        for index in 0..signature.parameter_types.len():
            let kind = signature.parameter_types.get(index)
            let name = `%p{index}`
            parameters.append(`{self.layouts.llvm_type(kind)} {name}`)
            arguments.append(Operand { kind: kind, value: name })
        let callee = self.object_dispatch('%data', slot)
        let result = self.object_invoke(callee, signature.return_type, arguments, '%data')
        let ty = self.layouts.llvm_type(result.kind)
        self.lines.append(result.kind == 'none' ? '    ret void' : `    ret {ty} {result.value}`)
        for line in self.defined_function(`internal {ty} {adapter}({', '.join(parameters)})`, self.lines):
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
        let ty = self.layouts.llvm_type(field.kind)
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
