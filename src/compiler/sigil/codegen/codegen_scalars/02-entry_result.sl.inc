    fn main_result_status(self, result: Operand) -> Result[string, CodegenError]:
        let parts = sum_parts(result.kind)
        let kind = parts.get(1)
        let ty = self.layouts.llvm_type(result.kind)
        let tag = self.output(`extractvalue {ty} {result.value}, 0`)
        let success = self.output(`icmp eq i8 {tag}, 1`)
        let label = self.next_label()
        self.lines.append(`    br i1 {success}, label %main_status{label}, label %main_error{label}`)
        self.lines.append(`main_error{label}:`)
        let payload = self.output(`extractvalue {ty} {result.value}, 2`)
        let error = Operand { kind: kind, value: payload }
        let protocol_layout = self.layouts.protocol_layout(kind)
        if protocol_layout is LoweredProtocol and protocol_layout.name == ERROR_PROTOCOL:
            let message = self.protocol_field_read(error, protocol_layout, 'message', 'string')
            self.lines.append(`    call void @sigil_error_report(ptr {message.value})`)
        else:
            try self.report_main_error_record(error)
        self.lines.append(`    br label %main_status{label}`)
        self.lines.append(`main_status{label}:`)
        let failed = self.output(`xor i1 {success}, true`)
        return Ok(self.output(`zext i1 {failed} to i32`))

    fn report_main_error_record(self, error: Operand) -> Result[None, CodegenError]:
        let layout = self.layouts.record_layout(error.kind)
        if layout is not LoweredRecord:
            return Err(CodegenError { message: `Native codegen cannot report {error.kind}` })
        let ty = self.layouts.llvm_type(error.kind)
        let message_index = layout.field_index('message')
        let message = self.output(`extractvalue {ty} {error.value}, {message_index}`)
        if error.kind == PIPELINE_ERROR_KIND:
            let index = layout.field_index('code')
            let code = self.output(`extractvalue {ty} {error.value}, {index}`)
            self.lines.append(`    call void @sigil_pipeline_error_report(ptr {code}, ptr {message})`)
            return Ok(None)
        let prefix = std_error_prefix(error.kind)
        let index = layout.field_index('reason')
        if prefix == '' or index < 0:
            return Err(CodegenError { message: `Native codegen cannot report {error.kind}` })
        let reason = self.layouts.enum_layout(layout.fields.get(index).kind)
        if reason is not EnumLayout:
            return Err(CodegenError { message: `Native codegen cannot report the reason of {error.kind}` })
        let names: list[string] = []
        for variant in reason.variants:
            let name = `.sigil.main.reason.{encoding.hex(encoding.utf8(variant))}`
            self.constants.set(name, variant)
            names.append(`ptr @{name}`)
        self.constants.set('.sigil.main.error.kind', prefix)
        self.native_declarations.set('.sigil.main.reasons',
            `@.sigil.main.reasons = private constant [{names.len()} x ptr] [{', '.join(names)}]`)
        let value = self.output(`extractvalue {ty} {error.value}, {index}`)
        self.lines.append(`    call void @sigil_std_error_report(ptr @.sigil.main.error.kind, ptr @.sigil.main.reasons, ptr {value}, ptr {message})`)
        return Ok(None)

    fn emit_return_value(self, value: Operand) -> Result[None, CodegenError]:
        if self.try_frames.len() == 0 and self.pending_exits.len() == 0 and self.task_scopes.len() == 0:
            return self.emit_immediate_return(value)
        let owned = Operand { ...value, value: self.retain(value), owned: true }
        return self.emit_control_exit(ControlExit { payload: owned })

    fn emit_immediate_return(self, value: Operand) -> Result[None, CodegenError]:
        if self.postconditions.len() != 0 or self.inherited_postconditions.len() != 0:
            if self.effect_returns and self.effect_signal != 'null':
                # Propagating an abort returns a dummy value through the ABI.
                # Only a completed return has a result to check.
                let signal = self.output(`load ptr, ptr {self.effect_signal}`)
                let completed = self.output(`icmp eq ptr {signal}, null`)
                let label = self.next_label()
                self.lines.append(`    br i1 {completed}, label %check_result{label}, label %return_value{label}`)
                self.lines.append(`check_result{label}:`)
                try self.check_postconditions(value)
                self.lines.append(`    br label %return_value{label}`)
                self.lines.append(`return_value{label}:`)
            else:
                try self.check_postconditions(value)
        if self.entry and self.returns.starts_with('Result['):
            let status = try self.main_result_status(value)
            self.release(value)
            self.release_function_values()
            self.lines.append(`    ret i32 {status}`)
        else if self.returns == 'none':
            self.release(value)
            self.release_function_values()
            self.lines.append(self.entry ? '    ret i32 0' : '    ret void')
        else:
            let owned = self.retain(value)
            self.release_function_values()
            self.lines.append(`    ret {self.layouts.llvm_type(self.returns)} {owned}`)
        return Ok(None)
