    fn json_record_functions(self, node: Node, layout: RecordLayout, request: Node, requirement: string) -> list[Node]:
        let library = self.modules.get(JSON_MODULE)
        if library is not ModuleExports:
            self.skip(request.token)
            return []
        let decoding = requirement == FROM_JSON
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
            for name in ['fields_of', 'field', 'field_result', 'converted', 'checked', 'problem']:
                let helper = library.proof_functions.get(name)
                if helper is not Signature:
                    self.skip(request.token)
                    return []
                self.import_signature_types(helper, library.layouts)
                let alias = `.derive.json.{name}`
                self.imported_functions.set(alias, helper)
                names.set(`read_{name}`, alias)
        let lines: list[string] = []
        let readers: list[string] = []
        let fields: map[string, string] = {}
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
            let found = `field{index}_`
            fields.set(column.value, found)
            let read = `try read_field[{element}](fields, '{column.value}')`
            if self.records.refinements.get(declared.kind) is RefinementLayout:
                let wide_name = `GeneratedWide{index}`
                let wide_alias = record_static_name(layout.source_name, `json_wide{index}`)
                names.set(wide_name, wide_alias)
                self.records.import_named_type(wide_alias, refinement_storage(declared.kind), self.records)
                let reader = `read_checked{index}`
                names.set(reader, record_static_name(layout.source_name, `json_read{index}`))
                readers.append(`fn {reader}(value: GeneratedJson) -> Result[{element}, GeneratedError]:`)
                readers.append(`    return read_checked({element}.from(try read_converted[{wide_name}](value)))`)
                readers.append('')
                read := `try read_field_result[{element}]('{column.value}', '{column.value}' in fields, {reader}(fields.get('{column.value}')))`
            if declared.has_default:
                let default_name = `stored_default{index}`
                let index = column.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                defaults.set(default_name, column.children.get(index))
                lines.append(`    let {found}: {element} = '{column.value}' in fields ? {read} : {default_name}`)
            else:
                lines.append(`    let {found}: {element} = {read}`)
            written.append(`{column.value}: {found}`)
        if decoding:
            for index in 0..layout.invariants.len():
                let clause = layout.invariants.get(index)
                let condition = `json_invariant{index}`
                let message = `json_violation{index}`
                defaults.set(condition, self.json_field_names(clause.children.get(0), fields))
                let text = self.precondition_excerpt(clause, self.exports.contract_lines)
                defaults.set(message, Node('StringLiteral', `{layout.source_name} breaks its {text}`, clause.token, []))
                lines.append(`    if not ({condition}):`)
                lines.append(`        return Err(read_problem({message}))`)
            lines.append(`    let decoded: {record_type} = GeneratedRecord \{ {', '.join(written)} \}`)
            lines.append('    return Ok(decoded)')
        else:
            lines.append('    return encoded')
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

    fn json_field_names(self, node: Node, fields: map[string, string], selector: bool = false) -> Node:
        let value = not selector and node.kind in ['Identifier', 'ClassMemberAccess'] ? fields.get(node.value, node.value) : node.value
        let children: list[Node] = []
        for index in 0..node.children.len():
            let relative = node.kind == 'ClassMemberAccess' or node.kind == 'ReceiverMember' and index == 1
            children.append(self.json_field_names(node.children.get(index), fields, relative))
        return Node(node.kind, value, node.token, children)
