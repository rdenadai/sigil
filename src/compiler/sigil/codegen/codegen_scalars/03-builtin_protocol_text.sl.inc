    fn write_protocol_value(self, layout: LoweredProtocol, address: string) -> Result[None, CodegenError]:
        let bits = self.output(`load {PROTOCOL_VALUE}, ptr {address}`)
        let value = Operand { kind: layout.name, value: bits }
        let data = self.protocol_part(value, 0)
        let table = self.protocol_part(value, 1)
        let method = layout.source.methods.get('to_string')
        if method is not ClassMethod:
            let writer = self.protocol_slot(table, layout.text_slot())
            self.lines.append(`    call void {writer}(ptr {data})`)
            return Ok(None)
        if not self.protocol_string_method(method):
            return Err(CodegenError { message: `Native codegen cannot format {layout.source.source_name} as text` })
        let writer = self.protocol_slot(table, layout.slot('to_string'))
        self.call_text_method(writer, data)
        return Ok(None)

    fn protocol_string_method(self, method: ClassMethod) -> bool:
        let signature = method.signature
        return (not method.is_static and not signature.asynchronous and not user_effects(signature) and
                signature.parameter_types.len() == 0 and signature.return_type == 'string')

    fn supports_protocol_text(self, kind: string, seen: set[string]) -> bool:
        if kind.starts_with('.refined.'):
            return self.supports_protocol_text(refinement_storage(kind), seen)
        if scalar(kind) or kind in ['none', 'string', 'complex'] or matrix_element_kind(kind) != '':
            return true
        if not seen.add(kind):
            return true
        let record_type = self.layouts.record_layout(kind)
        if record_type is LoweredRecord:
            for field in record_type.fields:
                if not self.supports_protocol_text(field.kind, seen):
                    return false
            return true
        let enumeration = self.layouts.enum_layout(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let payload = enumeration.records.get(variant, '')
                if payload != '' and not self.supports_protocol_text(payload, seen):
                    return false
            return true
        let protocol_layout = self.layouts.protocol_layout(kind)
        if protocol_layout is LoweredProtocol:
            let method = protocol_layout.source.methods.get('to_string')
            return method is not ClassMethod or self.protocol_string_method(method)
        if self.layouts.object_layout(kind) is LoweredClass or junction_kind(kind):
            return true
        let parts = match self.layouts.reference_family(kind):
            'list' => [list_element(kind)]
            'array' => [array_parts(kind).get(0)]
            'set' => [set_element(kind)]
            'tuple' => [variadic_tuple_element(kind)]
            'map' => map_parts(kind)
            _ => fixed_tuple_kind(kind) ? tuple_parts(kind) : kind.starts_with('Union[') ? union_parts(kind) : sum_parts(kind)
        if parts.len() == 0:
            return fixed_tuple_kind(kind)
        for part in parts:
            if not self.supports_protocol_text(part, seen):
                return false
        return true
