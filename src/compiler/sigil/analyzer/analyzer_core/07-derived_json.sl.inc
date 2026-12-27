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
            for name in ['fields_of', 'items_of', 'field', 'field_result', 'inside', 'converted', 'checked', 'problem']:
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
            if self.json_contains_checked_part(declared.kind):
                let reader = self.json_checked_reader(layout.source_name, declared.kind, element, names, readers)
                read := `try read_field_result[{element}]('{column.value}', '{column.value}' in fields, {reader}(fields.get('{column.value}')))`
            if declared.has_default:
                let default_name = `stored_default{index}`
                let index = column.children.get(0).kind == 'TypeAnnotation' ? 1 : 0
                let initializer = column.children.get(index)
                let expression = self.literal_field_default(initializer) ? initializer :
                    Node('CallExpression', self.record_initializer_name(layout, column.value), initializer.token, [])
                defaults.set(default_name, expression)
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
            let generated = self.derived_source_node(routine, names, defaults, offset)
            if routine.value == 'write_codec' and parameters.len() != 0:
                let children = [generated.children.get(0), generated.children.get(1), generated.children.get(2),
                                self.json_codec_parameters(node.children.get(0), layout.generics, requirement),
                                generated.children.get(4)]
                generated := Node(generated.kind, generated.value, generated.token, children)
            routines.append(generated)
        return routines

    fn json_codec_parameters(self, original: Node, declared: GenericParameters, requirement: string) -> Node:
        let parameters: list[Node] = []
        for parameter in original.children:
            if self.records.covers(`${parameter.value}`, requirement, declared):
                parameters.append(parameter)
                continue
            let at = parameter.token
            let required = Node('TypeAnnotation', requirement, at, [])
            let existing = parameter.children.get(0, required)
            let bounds: list[Node] = [required]
            if parameter.children.len() != 0:
                if existing.kind == 'BoundTypes':
                    for bound in existing.children:
                        bounds.append(bound)
                else:
                    bounds.append(existing)
            let annotation = bounds.len() == 1 ? required : Node('BoundTypes', '', at, bounds)
            parameters.append(Node(parameter.kind, parameter.value, at, [annotation]))
        return Node(original.kind, original.value, original.token, parameters)

    fn json_checked_collection(self, kind: string) -> string:
        if kind == JSON_TYPE:
            return ''
        return match self.records.base(kind):
            'Option' => 'Option'
            'list' => 'list'
            'map' => self.records.arguments(kind).get(0) == 'string' ? 'map' : ''
            _ => ''

    fn json_collection_part(self, kind: string) -> string:
        return self.records.arguments(kind).get(self.records.base(kind) == 'map' ? 1 : 0)

    fn json_contains_checked_part(self, kind: string) -> bool:
        let element = kind
        loop self.json_checked_collection(element) != '':
            element := self.json_collection_part(element)
        return self.records.refinements.get(element) is RefinementLayout

    fn json_checked_reader(self, record_name: string, kind: string, element: string,
                           names: map[string, string], readers: list[string]) -> string:
        let index = names.len()
        let reader = `read_checked{index}`
        names.set(reader, record_static_name(record_name, `json_read{index}`))
        let collection = self.json_checked_collection(kind)
        let argument = collection == '' ? refinement_storage(kind) : self.json_collection_part(kind)
        let part = `GeneratedPart{index}`
        let alias = record_static_name(record_name, `json_part{index}`)
        names.set(part, alias)
        self.records.import_named_type(alias, argument, self.records)
        let nested = collection == '' ? '' : self.json_checked_reader(record_name, argument, part, names, readers)
        readers.append(`fn {reader}(value: GeneratedJson) -> Result[{element}, GeneratedError]:`)
        if collection == '':
            readers.append(`    return read_checked({element}.from(try read_converted[{part}](value)))`)
        else if collection == 'Option':
            readers.append('    if value is None:')
            readers.append('        return Ok(None)')
            readers.append(`    return Ok(try {nested}(value))`)
        else if collection == 'list':
            readers.append(`    let found: {element} = []`)
            readers.append('    for item in try read_items_of(value):')
            readers.append(`        let position = ''.join(['[', string(found.len()), ']'])`)
            readers.append(`        found.append(try read_inside[{part}](position, {nested}(item)))`)
            readers.append('    return Ok(found)')
        else:
            readers.append('    let entries = try read_fields_of(value)')
            readers.append(`    let found: {element} = \{\}`)
            readers.append('    for key in entries:')
            readers.append(`        found.set(key, try read_field_result[{part}](key, true, {nested}(entries.get(key))))`)
            readers.append('    return Ok(found)')
        readers.append('')
        return reader

    fn json_field_names(self, node: Node, fields: map[string, string], selector: bool = false) -> Node:
        let value = not selector and node.kind in ['Identifier', 'ClassMemberAccess'] ? fields.get(node.value, node.value) : node.value
        let children: list[Node] = []
        for index in 0..node.children.len():
            let relative = node.kind == 'ClassMemberAccess' or node.kind == 'ReceiverMember' and index == 1
            children.append(self.json_field_names(node.children.get(index), fields, relative))
        return Node(node.kind, value, node.token, children)

    fn json_literal_tree(self, node: Node) -> bool:
        if node.kind in ['BooleanLiteral', 'FloatLiteral', 'IntegerLiteral', 'NoneLiteral', 'StringLiteral', 'StringTemplate']:
            return true
        if node.kind == 'SetLiteral':
            return node.children.len() == 0
        if node.kind == 'Parenthesized':
            return self.json_literal_tree(node.children.get(0))
        if node.kind == 'TernaryExpression':
            return self.json_literal_tree(node.children.get(1)) and self.json_literal_tree(node.children.get(2))
        if node.kind == 'UnaryExpression' and node.token.kind in ['+', '-']:
            return self.json_literal_tree(node.children.get(0))
        if node.kind == 'CastExpression':
            return self.records.accepts(JSON_TYPE, type_name(node.value))
        if node.kind in ['Identifier', 'ClassMemberAccess']:
            let position = self.lookup(node.value)
            if position >= 0:
                let declared = self.bindings.get(position).type_name
                let receiver = self.narrowed.get(position, declared)
                if node.kind == 'Identifier':
                    return self.records.accepts(JSON_TYPE, receiver)
                if node.children.len() == 1:
                    let kind = self.json_leaf_field(receiver, node.children.get(0))
                    return kind != '' and self.records.accepts(JSON_TYPE, kind)
            return false
        if node.kind == 'CallExpression' and self.lookup(node.value) < 0:
            let position = self.functions.get(node.value, -1)
            let routine = position >= 0 ? self.signatures.get(position) : self.imported_functions.get(node.value)
            return (routine is Signature and not routine.asynchronous and routine.generics.names.len() == 0 and
                    self.records.accepts(JSON_TYPE, routine.return_type))
        if node.kind not in ['ListLiteral', 'MapLiteral']:
            return false
        for child in node.children:
            if node.kind == 'MapLiteral':
                if (child.kind != 'MapEntry' or child.children.get(0).kind != 'StringLiteral' or
                    not self.json_literal_tree(child.children.get(1))):
                    return false
            else if not self.json_literal_tree(child):
                return false
        return true

    fn json_leaf_field(self, receiver: string, member: Node) -> string:
        if member.kind != 'ClassMemberAccess':
            return ''
        let kind = ''
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            let owner = self.find_class_owner(layout, member.value, false)
            if owner is ClassLayout:
                let field = owner.fields.get(member.value)
                if field is ClassField:
                    kind := self.projected_field(receiver, owner, field)
        else:
            let record_layout = self.records.get(receiver)
            if record_layout is RecordLayout:
                let field = record_layout.field(member.value)
                if field is RecordField:
                    kind := self.records.substitute(field.kind, self.records.bindings(record_layout, receiver))
        if kind == '' or member.children.len() != 1:
            return kind
        return self.json_leaf_field(kind, member.children.get(0))
