    fn unsendable_worker_part(self, written: string, seen: set[string]) -> string:
        let kind = refinement_storage(written)
        if (kind == '' or kind == 'Unknown' or kind.starts_with('$') or
            kind in ['none', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'complex', 'string']):
            return ''
        let family = self.records.base(kind)
        if family in ['Matrix', 'Tensor',
                      'sigil_module_3_std_6_system_6_shared___SharedBuffer',
                      'sigil_module_3_std_10_concurrent_6_worker___Sender',
                      'sigil_module_3_std_10_concurrent_6_worker___Receiver']:
            return ''
        if not seen.add(kind):
            return ''
        let parts: list[string] = []
        let enumeration = self.records.enum_type(kind)
        let record_layout = self.records.get(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let template = enumeration.variant_results.get(variant, '')
                let arguments = self.records.variant_arguments(enumeration, variant, kind)
                if arguments is None and kind.contains('$') and self.records.variant_viable(enumeration, variant, kind):
                    arguments := self.records.variant_arguments(enumeration, variant, template)
                let layout = self.records.get(enumeration.records.get(variant, ''))
                if layout is RecordLayout and arguments is not None:
                    let applied = self.records.apply_type(layout.name, arguments ?? [])
                    let bindings = self.records.bindings(layout, applied)
                    for field in layout.fields:
                        parts.append(self.records.substitute(field.kind, bindings))
        else if record_layout is RecordLayout and self.records.protocol_layout(kind) is None:
            let bindings = self.records.bindings(record_layout, kind)
            for field in record_layout.fields:
                parts.append(self.records.substitute(field.kind, bindings))
        else if family in ['list', 'array', 'set', 'map', 'tuple', 'tuple...', 'Option', 'Result', 'Union']:
            parts := self.records.arguments(kind)
            if family == 'array':
                parts := [parts.get(0)]
        else:
            return kind
        for part in parts:
            let invalid = self.unsendable_worker_part(part, seen)
            if invalid != '':
                return invalid
        return ''

    fn worker_sendable(self, kind: string, token: Token) -> bool:
        let invalid = self.unsendable_worker_part(kind, {})
        if invalid == '':
            return true
        let family = self.records.base(invalid)
        let shown = self.records.shown(invalid, source_types=true)
        let note = 'Only plain values cross between workers'
        let guidance = 'Send the values that it is made from'
        if self.records.class_ancestors.contains(family):
            note := 'Values cross between workers by copy, and an object has an identity and fields that change'
            guidance := 'Send a record with the fields that the worker needs'
        else if self.records.protocol_layout(invalid) is RecordLayout:
            note := 'A protocol value can hold an object'
            guidance := 'Send the record or the basic value itself'
        else if self.records.is_callable_kind(invalid):
            note := 'A function value can hold objects of its worker'
            guidance := 'Send the values, and name the function in the worker'
        else if family in ['any', 'all']:
            note := 'A junction can hold an object'
            guidance := 'Send a list, and build the junction in the worker'
        let held = self.records.shown(kind, source_types=true)
        let inside = kind == invalid ? '' : `: it holds '{shown}'`
        self.error(token, 'E0329', `Type '{held}' is not sendable between workers{inside}`, note=note, help=guidance)
        return false
