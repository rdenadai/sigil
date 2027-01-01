    fn format_composite_text(self, operand: Operand, node: Node) -> Result[Operand, CodegenError]:
        let kind = operand.kind
        if not self.layouts.available(kind) and kind != 'none':
            return Err(unsupported(node))
        let printer = self.text_printer(kind)
        let ty = self.layouts.payload_type(kind)
        let slot = self.entry_slot(ty)
        let value = kind == 'none' ? '0' : self.retain(operand)
        self.lines.append(`    store {ty} {value}, ptr {slot}`)
        self.native_declarations.set('sigil_text_begin', 'declare void @sigil_text_begin()')
        self.native_declarations.set('sigil_text_end', 'declare ptr @sigil_text_end()')
        self.lines.append('    call void @sigil_text_begin()')
        self.lines.append(`    call void {printer}(ptr {slot})`)
        let text = self.output('call ptr @sigil_text_end()')
        self.release(Operand { ...operand, owned: true })
        return Ok(Operand { kind: 'string', value: text, owned: true })

    fn text_printer(self, kind: string) -> string:
        if kind.starts_with('.refined.'):
            return self.text_printer(refinement_storage(kind))
        if junction_kind(kind):
            return self.junction_printer(kind)
        if matrix_element_kind(kind) != '':
            self.native_declarations.set('sigil_matrix_print_item', 'declare void @sigil_matrix_print_item(ptr)')
            return '@sigil_matrix_print_item'
        # These callbacks already consume the ABI's address of an element, including byte-sized bools.
        let runtime = match kind:
            'string' => 'sigil_print_string_item'
            'char' => 'sigil_print_char_item'
            'byte' or 'bool' => `sigil_junction_print_{kind}`
            'int8' => 'sigil_junction_print_i8'
            'int32' => 'sigil_junction_print_i32'
            'int64' => 'sigil_junction_print_i64'
            'float32' => 'sigil_junction_print_f32'
            'float64' => 'sigil_junction_print_f64'
            _ => ''
        if runtime != '':
            self.native_declarations.set(runtime, `declare void @{runtime}(ptr)`)
            return `@{runtime}`
        self.layouts.register_text(kind)
        return self.text_printer_name(kind)

    fn text_printer_name(self, kind: string) -> string:
        return `@.sigil.text.{encoding.hex(encoding.utf8(kind))}`

    fn emit_text_printers(self, sections: list[string]) -> Result[None, CodegenError]:
        # Translating a printer can discover more types. Register each before traversing its fields.
        let index: int64 = 0
        loop index < self.layouts.text_types.len():
            let kind = self.layouts.text_types.get(index)
            index += 1
            self.lines := []
            self.allocations := []
            self.cursor := 0
            try self.write_value_text(kind, '%address')
            self.lines.append('    ret void')
            let name = self.text_printer_name(kind)
            for line in self.defined_function(`internal void {name}(ptr %address)`, self.lines):
                sections.append(line)
        return Ok(None)

    fn put_text(self, text: string) -> None:
        let name = `.text.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(name, text)
        self.native_declarations.set('sigil_put', 'declare void @sigil_put(ptr)')
        self.lines.append(`    call void @sigil_put(ptr @{name})`)

    fn write_value_text(self, kind: string, address: string) -> Result[None, CodegenError]:
        if kind == 'none':
            self.put_text('None')
            return Ok(None)
        if kind == 'complex':
            let value = self.output(`load {COMPLEX_VALUE}, ptr {address}`)
            let text = self.complex_text(value)
            self.native_declarations.set('sigil_print_string_value', 'declare void @sigil_print_string_value(ptr)')
            self.lines.append(`    call void @sigil_print_string_value(ptr {text.value})`)
            self.release(text)
            return Ok(None)
        let family = self.layouts.reference_family(kind)
        if family in ['list', 'array', 'set', 'map', 'tuple']:
            let parts = match family:
                'list' => [list_element(kind)]
                'array' => [array_parts(kind).get(0)]
                'set' => [set_element(kind)]
                'tuple' => [variadic_tuple_element(kind)]
                _ => map_parts(kind)
            let value = self.output(`load ptr, ptr {address}`)
            let arguments = [`ptr {value}`]
            let types = ['ptr']
            for part in parts:
                arguments.append(`ptr {self.text_printer(part)}`)
                types.append('ptr')
            let callee = `sigil_print_{family}`
            self.native_declarations.set(callee, `declare void @{callee}({', '.join(types)})`)
            self.lines.append(`    call void @{callee}({', '.join(arguments)})`)
            return Ok(None)
        let layout = self.layouts.record_layout(kind)
        if layout is LoweredRecord:
            self.write_record_text(layout, layout.source_name, address)
            return Ok(None)
        let enumeration = self.layouts.enum_layout(kind)
        if enumeration is EnumLayout:
            self.write_enum_text(enumeration, address)
            return Ok(None)
        if self.layouts.object_layout(kind) is LoweredClass:
            self.write_object_text(address)
            return Ok(None)
        let protocol_layout = self.layouts.protocol_layout(kind)
        if protocol_layout is LoweredProtocol:
            return self.write_protocol_value(protocol_layout, address)
        if fixed_tuple_kind(kind):
            let parts = tuple_parts(kind)
            self.put_text('(')
            for index in 0..parts.len():
                if index != 0:
                    self.put_text(', ')
                self.write_text_field(kind, parts.get(index), address, index)
            self.put_text(parts.len() == 1 ? ',)' : ')')
            return Ok(None)
        if kind.starts_with('Union['):
            self.write_union_text(kind, address)
            return Ok(None)
        let parts = sum_parts(kind)
        if parts.len() != 0:
            self.write_sum_text(kind, parts, address)
            return Ok(None)
        # The analyzer rejects a program that shows one of these. A generic method that shows its type parameter, such
        # as Deque.to_string, is still compiled for them, and nothing asks for its text but a dynamic print.
        let textless = self.textless_name(kind)
        if textless != '':
            self.put_text(textless)
            return Ok(None)
        return Err(CodegenError { message: `Native codegen cannot format {kind} as text` })

    fn textless_name(self, kind: string) -> string:
        if kind.starts_with('Callable'):
            return '<function>'
        if kind.starts_with('Iterator['):
            return '<iterator>'
        if kind.starts_with('Task['):
            return '<task>'
        return kind.starts_with('range[') ? '<range>' : ''

    fn write_text_field(self, kind: string, part: string, address: string, index: int64) -> None:
        let field = self.output(`getelementptr {self.layouts.llvm_type(kind)}, ptr {address}, i32 0, i32 {index}`)
        self.lines.append(`    call void {self.text_printer(part)}(ptr {field})`)

    fn write_record_text(self, layout: LoweredRecord, name: string, address: string) -> None:
        self.put_text(''.join([name, ' { ']))
        for index in 0..layout.fields.len():
            let field = layout.fields.get(index)
            self.put_text(index == 0 ? `{field.name}: ` : `, {field.name}: `)
            self.write_text_field(layout.name, field.kind, address, index)
        self.put_text(layout.fields.len() == 0 ? '}' : ' }')

    fn write_union_text(kind: string, address: string) -> None:
        let parts = union_parts(kind)
        let cases: list[string] = []
        for index in 0..parts.len():
            cases.append(`i32 {index}, label %variant{index}`)
        let tag = self.output(`load i32, ptr {address}`)
        self.lines.append(`    switch i32 {tag}, label %done [ {' '.join(cases)} ]`)
        for index in 0..parts.len():
            self.lines.append(`variant{index}:`)
            self.write_text_field(kind, parts.get(index), address, index + 1)
            self.lines.append('    br label %done')
        self.lines.append('done:')

    fn write_sum_text(self, kind: string, parts: list[string], address: string) -> None:
        let option = parts.len() == 1
        let tag = self.output(`load {option ? 'i1' : 'i8'}, ptr {address}`)
        let present = option ? tag : self.output(`icmp eq i8 {tag}, 1`)
        self.lines.append(`    br i1 {present}, label %present, label %absent`)
        self.lines.append('present:')
        if not option:
            self.put_text('Ok(')
        self.write_text_field(kind, parts.get(0), address, 1)
        if not option:
            self.put_text(')')
        self.lines.append('    br label %done')
        self.lines.append('absent:')
        if option:
            self.put_text('None')
        else:
            self.put_text('Err(')
            self.write_text_field(kind, parts.get(1), address, 2)
            self.put_text(')')
        self.lines.append('    br label %done')
        self.lines.append('done:')

    fn write_enum_text(self, layout: EnumLayout, address: string) -> None:
        let value = self.output(`load ptr, ptr {address}`)
        let header = '{ i64, ptr, i64 }'
        let tag_address = self.output(`getelementptr {header}, ptr {value}, i32 0, i32 2`)
        let tag = self.output(`load i64, ptr {tag_address}`)
        let cases: list[string] = []
        for index in 0..layout.variants.len():
            cases.append(`i64 {index}, label %variant{index}`)
        self.lines.append(`    switch i64 {tag}, label %done [ { ' '.join(cases) } ]`)
        for index in 0..layout.variants.len():
            let variant = layout.variants.get(index)
            let record_layout = self.layouts.record_layout(layout.records.get(variant, ''))
            self.lines.append(`variant{index}:`)
            if record_layout is LoweredRecord and record_layout.fields.len() > 0:
                let fields = self.output(`getelementptr {header}, ptr {value}, i32 1`)
                self.write_record_text(record_layout, variant, fields)
            else:
                self.put_text(variant)
            self.lines.append('    br label %done')
        self.lines.append('done:')

    fn write_object_text(self, address: string) -> None:
        let value = self.output(`load ptr, ptr {address}`)
        let table = self.object_vtable(value)
        let entry = self.output(`getelementptr ptr, ptr {table}, i64 {CLASS_TEXT_SLOT}`)
        let writer = self.output(`load ptr, ptr {entry}`)
        let custom = self.output(`icmp ne ptr {writer}, null`)
        self.lines.append(`    br i1 {custom}, label %custom_text, label %class_name`)
        self.lines.append('class_name:')
        let name_address = self.output(`getelementptr ptr, ptr {table}, i64 {CLASS_NAME_SLOT}`)
        let name = self.output(`load ptr, ptr {name_address}`)
        self.native_declarations.set('sigil_put', 'declare void @sigil_put(ptr)')
        self.lines.append(`    call void @sigil_put(ptr {name})`)
        self.lines.append('    br label %done')
        self.lines.append('custom_text:')
        self.call_text_method(writer, value)
        self.lines.append('    br label %done')
        self.lines.append('done:')

    fn call_text_method(self, writer: string, value: string) -> None:
        self.native_declarations.set('sigil_text_pause', 'declare ptr @sigil_text_pause()')
        self.native_declarations.set('sigil_text_resume', 'declare void @sigil_text_resume(ptr, ptr)')
        let paused = self.output('call ptr @sigil_text_pause()')
        let text = self.output(`call ptr {writer}(ptr {value})`)
        self.lines.append(`    call void @sigil_text_resume(ptr {paused}, ptr {text})`)
