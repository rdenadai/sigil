    fn json_record_functions(self, node: Node, layout: RecordLayout, request: Node, requirement: string) -> list[Node]:
        let library = self.modules.get(JSON_MODULE)
        if library is not ModuleExports:
            self.skip(request.token)
            return []
        let decoding = requirement == FROM_JSON
        if decoding and layout.invariants.len() != 0:
            self.skip(request.token)
            return []
        let method = decoding ? 'from_json' : 'to_json'
        let names: map[string, string] = {
            'write_codec': record_static_name(layout.source_name, method),
            'GeneratedRecord': layout.source_name,
            'GeneratedJson': '.derive.json.value',
            'GeneratedError': '.derive.json.error',
        }
        self.records.import_named_type('.derive.json.value', JSON_TYPE, library.layouts)
        let error = library.record_types.get('JsonError', '')
        if error == '':
            self.skip(request.token)
            return []
        self.records.import_named_type('.derive.json.error', error, library.layouts)
        if decoding:
            for name in ['fields_of', 'field']:
                let helper = library.proof_functions.get(name)
                if helper is not Signature:
                    self.skip(request.token)
                    return []
                self.import_signature_types(helper, library.layouts)
                let alias = `.derive.json.{name}`
                self.imported_functions.set(alias, helper)
                names.set(`read_{name}`, alias)
        let lines: list[string] = []
        let parameters = layout.generics.names
        let generics = parameters.len() == 0 ? '' : `[{', '.join(parameters)}]`
        let record_type = `GeneratedRecord{generics}`
        if decoding:
            lines.append(`fn write_codec{generics}(value: GeneratedJson) -> Result[{record_type}, GeneratedError]:`)
            lines.append('    let fields = try read_fields_of(value)')
        else:
            lines.append(`fn write_codec{generics}(value: {record_type}) -> GeneratedJson:`)
            lines.append('    let encoded: map[string, GeneratedJson] = {}')
        let written: list[string] = []
        let defaults: map[string, Node] = {}
        for column in node.children:
            if column.kind != 'RecordField':
                continue
            if not decoding:
                lines.append(`    encoded.set('{column.value}', value.{column.value}.to_json())`)
                continue
            let declared = layout.field(column.value)
            if declared is not RecordField:
                self.skip(column.token)
                return []
            let index = written.len()
            let alias = record_static_name(layout.source_name, `json_field{index}`)
            let element = `GeneratedField{index}`
            names.set(element, alias)
            self.records.import_named_type(alias, declared.kind, self.records)
            let read = `try read_field[{element}](fields, '{column.value}')`
            let found = `field{index}_`
            if declared.has_default:
                let default_name = `stored_default{index}`
                defaults.set(default_name, column.children.get(1))
                lines.append(`    let {found}: {element} = '{column.value}' in fields ? {read} : {default_name}`)
            else:
                lines.append(`    let {found}: {element} = {read}`)
            written.append(`{column.value}: {found}`)
        if decoding:
            lines.append(`    let decoded: {record_type} = GeneratedRecord \{ {', '.join(written)} \}`)
            lines.append('    return Ok(decoded)')
        else:
            lines.append('    return encoded')
        let scanned = scan(lines)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(request.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += lines.len() + 1
        return [self.derived_source_node(parsed.nodes.get(0), names, defaults, offset)]
