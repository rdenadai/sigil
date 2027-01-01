    fn settings_record_functions(self, node: Node, layout: RecordLayout, request: Node) -> list[Node]:
        if layout.generics.names.len() != 0:
            self.error(request.token, 'E0410', `A record with type parameters cannot derive {request.value}`)
            return []
        let library = self.modules.get(SETTINGS_MODULE)
        if library is not ModuleExports:
            self.skip(request.token)
            return []
        let names: map[string, string] = {
            'write_settings': record_static_name(layout.source_name, 'from_settings'),
            'GeneratedRecord': layout.source_name,
            'GeneratedGiven': '.derive.settings.given',
            'GeneratedError': '.derive.settings.error',
        }
        let given = library.proof_functions.get('done')
        let fault = library.record_types.get('SettingsError', '')
        if given is not Signature or fault == '':
            self.skip(request.token)
            return []
        self.records.import_named_type('.derive.settings.given', given.parameter_types.get(0), library.layouts)
        self.records.import_named_type('.derive.settings.error', fault, library.layouts)
        for name in ['field_text', 'missing_field', 'field_result', 'done', 'checked', 'problem', 'enum_of',
                     'string_of', 'secret_of', 'bool_of', 'byte_of', 'int8_of', 'int32_of', 'int64_of', 'float32_of', 'float64_of']:
            let helper = library.proof_functions.get(name)
            if helper is not Signature:
                self.skip(request.token)
                return []
            self.import_signature_types(helper, library.layouts)
            let alias = `.derive.settings.{name}`
            names.set(`settings_{name}`, alias)
            self.imported_functions.set(alias, helper)

        let readers: list[string] = []
        let lines = ['fn write_settings(given: GeneratedGiven) -> Result[GeneratedRecord, GeneratedError]:']
        let taken: list[string] = []
        let fields: list[string] = []
        let values: map[string, string] = {}
        let defaults: map[string, Node] = {}
        for column in node.children:
            if column.kind != 'RecordField':
                continue
            let declared = layout.field(column.value)
            if declared is not RecordField:
                self.skip(column.token)
                return []
            let index = fields.len()
            let optional = self.records.base(declared.kind) == 'Option'
            let payload = optional ? self.records.arguments(declared.kind).get(0) : declared.kind
            let read = self.settings_text_reader(layout, payload, names, readers, allow_list=true)
            if read == '':
                self.error(column.token, 'E0410', `'{layout.source_name}' cannot derive {request.value}: the field '{column.value}' does not have it`)
                return []
            let type_name = `GeneratedSetting{index}`
            let alias = record_static_name(layout.source_name, `setting_type{index}`)
            names.set(type_name, alias)
            self.records.import_named_type(alias, declared.kind, self.records)
            let field_reader = `setting_field{index}`
            names.set(field_reader, record_static_name(layout.source_name, field_reader))
            let key = column.value.upper()
            readers.append(`fn {field_reader}(given: GeneratedGiven) -> Result[{type_name}, GeneratedError]:`)
            readers.append(`    let text = settings_field_text(given, '{key}')`)
            readers.append('    if text is None:')
            if declared.has_default:
                let value = `stored_default{index}`
                let position = column.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                defaults.set(value, column.children.get(position))
                readers.append(`        return Ok({value})`)
            else if optional:
                readers.append('        return Ok(None)')
            else:
                readers.append(`        return Err(settings_missing_field(given, '{key}'))`)
            readers.append(`    return Ok(try settings_field_result(given, '{key}', {read}(text)))`)
            readers.append('')
            lines.append(`    let found{index}: Result[{type_name}, GeneratedError] = {field_reader}(given)`)
            let value = `setting_value{index}`
            taken.append(`    let {value} = try found{index}`)
            fields.append(`{column.value}: {value}`)
            values.set(column.value, value)
        lines.append('    try settings_done(given)')
        for line in taken:
            lines.append(line)
        for index in 0..layout.invariants.len():
            let clause = layout.invariants.get(index)
            let condition = `setting_invariant{index}`
            let message = `invalid_setting{index}`
            defaults.set(condition, self.json_field_names(clause.children.get(0), values))
            let text = self.precondition_excerpt(clause, self.exports.contract_lines)
            defaults.set(message, Node('StringLiteral', `{layout.source_name} breaks its {text}`, clause.token, []))
            lines.append(`    if not ({condition}):`)
            lines.append(`        return Err(settings_problem({message}))`)
        lines.append(`    return Ok(GeneratedRecord \{ {', '.join(fields)} \})`)
        for line in lines:
            readers.append(line)
        let scanned = scan(readers)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(request.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += readers.len() + 1
        let routines: list[Node] = []
        for routine in parsed.nodes:
            routines.append(self.derived_source_node(routine, names, defaults, offset))
        return routines

    fn settings_text_reader(self, layout: RecordLayout, kind: string, names: map[string, string],
                            lines: list[string], allow_list: bool) -> string:
        if kind in ['string', 'bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64']:
            return `settings_{kind}_of`
        if kind == 'sigil_module_3_std_6_system_8_settings___Secret':
            return 'settings_secret_of'
        let refined = self.records.refinements.get(kind) is RefinementLayout
        let listed = allow_list and self.records.base(kind) == 'list'
        if not refined and not listed and self.records.fieldless_enum(kind) is None:
            return ''
        let index = names.len()
        let type_name = `GeneratedText{index}`
        let alias = record_static_name(layout.source_name, `settings_text_type{index}`)
        names.set(type_name, alias)
        self.records.import_named_type(alias, kind, self.records)
        let reader = `settings_read{index}`
        names.set(reader, record_static_name(layout.source_name, reader))
        let child = ''
        if refined or listed:
            let element = refined ? refinement_storage(kind) : self.records.arguments(kind).get(0)
            child := self.settings_text_reader(layout, element, names, lines, allow_list=false)
            if child == '':
                return ''
        lines.append(`fn {reader}(text: string) -> Result[{type_name}, string]:`)
        if refined:
            lines.append(`    return settings_checked({type_name}.from(try {child}(text)))`)
        else if listed:
            lines.append(`    let items: {type_name} = []`)
            lines.append(`    if text.trim() != '':`)
            lines.append(`        for item in text.split(','):`)
            lines.append(`            items.append(try {child}(item.trim()))`)
            lines.append('    return Ok(items)')
        else:
            lines.append(`    return settings_enum_of[{type_name}](text)`)
        lines.append('')
        return reader
