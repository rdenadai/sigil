    fn record_static_call(self, node: Node, member: Node, layout: RecordLayout, expected: string) -> string:
        let signature = layout.static_methods.get(member.value)
        if (signature is Signature and member.kind == 'ClassMemberAccess' and member.children.len() == 0 and
            signature.generics.names.len() == 0 and member.value == 'from_json'):
            return self.named_function_value(node, signature, expected)
        if member.kind != 'CallExpression' or signature is not Signature:
            self.skip(member.token)
            return ''
        if member.value == 'default' and layout.generics.names.len() == 0:
            let reason = self.derived_default_problem(layout.name, {})
            if reason != '':
                self.error(member.token, 'E0362', `The type '{layout.source_name}' has no 'default'`,
                           note=reason, help=self.default_help(reason))
                return ''
        let owner = self.modules.get(signature.module_name)
        if owner is ModuleExports:
            for kind in signature.parameter_types:
                self.records.import_type(kind, owner.layouts)
            self.records.import_type(signature.return_type, owner.layouts)
        self.track_blocking_call(member, signature)
        let returned = self.call_signature(member, signature, expected)
        self.annotate(node, returned, '@bound-static', layout.name, variant=layout.name)
        return returned

    fn add_record_derives(self, nodes: list[Node], delayed: bool = false) -> list[Node]:
        let generated: list[Node] = []
        for node in nodes:
            if delayed != self.record_needs_lengths(node):
                continue
            if node.kind == 'EnumDeclaration':
                let enumeration = self.records.enum_type(node.value)
                let requested = self.derived_names.get(node.value, [])
                if enumeration is EnumLayout and requested.len() > 0:
                    if requested.len() != 1:
                        self.error(requested.get(1).token, 'E0410', '\'Comparable\' is already in this @derive',
                                   help='Remove one of the two')
                        return generated
                    enumeration.ordered_by_fields := true
                continue
            if node.kind != 'RecordDeclaration':
                continue
            let layout = self.records.get(node.value)
            if layout is not RecordLayout:
                continue
            let collected: set[string] = {}
            for request in self.derived_names.get(node.value, []):
                let derived_protocol = self.records.protocol_layout(request.value)
                if (request.value == 'Comparable' and
                    (derived_protocol is None or derived_protocol.name == 'sigil_module_3_std_8_language_4_core___Comparable')):
                    if not collected.add(request.value):
                        self.error(request.token, 'E0410', '\'Comparable\' is already in this @derive',
                                   help='Remove one of the two')
                        return generated
                    layout.ordered_by_fields := true
                    continue
                if (request.value in ['Addable', 'Subtractable', 'Negatable'] and
                    (derived_protocol is None or derived_protocol.name.starts_with('sigil_module_3_std_8_language_4_core___'))):
                    if not collected.add(request.value):
                        self.error(request.token, 'E0410', `'{request.value}' is already in this @derive`, help='Remove one of the two')
                        return generated
                    for routine in self.record_arithmetic_functions(node, layout, request):
                        generated.append(routine)
                    continue
                if derived_protocol is not RecordLayout or derived_protocol.name not in [
                    'sigil_module_3_std_4_data_6_sqlite___FromRow', FROM_JSON, TO_JSON, CORE_DEFAULT, SETTINGS_TYPE
                ]:
                    self.skip(request.token)
                    return generated
                if not collected.add(derived_protocol.name):
                    self.error(request.token, 'E0410', `'{request.value}' is already in this @derive`, help='Remove one of the two')
                    return generated
                if derived_protocol.name == CORE_DEFAULT:
                    for routine in self.record_default_functions(node, layout, request):
                        generated.append(routine)
                    continue
                if derived_protocol.name == FROM_JSON or derived_protocol.name == TO_JSON:
                    for routine in self.json_record_functions(node, layout, request, derived_protocol.name):
                        generated.append(routine)
                    continue
                if derived_protocol.name == SETTINGS_TYPE:
                    for routine in self.settings_record_functions(node, layout, request):
                        generated.append(routine)
                    continue
                if layout.generics.names.len() != 0:
                    self.error(request.token, 'E0410', `A record with type parameters cannot derive {request.value}`,
                               note='The columns of a table have the types that SQLite knows')
                    return generated
                for routine in self.sqlite_row_functions(node, layout, request):
                    generated.append(routine)
        return generated

    fn bind_record_derives(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind == 'RecordDeclaration' and self.derived_names.get(node.value) is not None:
                let layout = self.records.get(node.value)
                if layout is RecordLayout:
                    for name in ['from_row', 'from_json', 'to_json', 'from_settings', 'default', 'add', 'subtract', 'negate']:
                        let index = self.functions.get(record_static_name(node.value, name), -1)
                        if index >= 0:
                            layout.static_methods.set(name, self.signatures.get(index))

    fn invalid_order_field(self, owner: Node, declaration: Node, layout: RecordLayout) -> bool:
        for field in declaration.children:
            if field.kind != 'RecordField':
                continue
            let item = layout.field(field.value)
            if item is RecordField:
                let failure = self.records.order_problem(item.kind, layout.generics)
                if failure is OrderProblem:
                    let shown = self.records.shown(item.kind, source_types=true)
                    let note = failure.note == '' ? `Values of type {shown} have no order` : failure.note
                    let message = `'{owner.value}' cannot derive Comparable: the field '{field.value}' does not have it`
                    self.error(field.token, 'E0410', message, note=note, help=failure.help)
                    return true
        return false

    fn check_derived_ordering(self, nodes: list[Node]) -> None:
        for node in nodes:
            let record_layout = node.kind == 'RecordDeclaration' ? self.records.get(node.value) : None
            let enumeration = node.kind == 'EnumDeclaration' ? self.records.enum_type(node.value) : None
            if record_layout is RecordLayout:
                for request in self.derived_names.get(node.value, []):
                    if request.value not in ['Addable', 'Subtractable', 'Negatable']:
                        continue
                    let method = request.value == 'Addable' ? 'add' : request.value == 'Subtractable' ? 'subtract' : 'negate'
                    for field in record_layout.fields:
                        if field.kind.contains('$'):
                            continue
                        if self.records.value_conformance(field.kind, request.value, record_layout.generics) != '':
                            let anchor = request.token
                            for declaration in node.children:
                                if declaration.kind == 'RecordField' and declaration.value == field.name:
                                    anchor := declaration.token
                                    break
                            self.error(anchor, 'E0410', `'{node.value}' cannot derive {request.value}: the field '{field.name}' does not have it`,
                                       note=`Values of type {self.records.shown(field.kind)} have no '{method}'`)
                            return
            let kind = (record_layout is RecordLayout and record_layout.ordered_by_fields and record_layout.generics.names.len() == 0 ? record_layout.name :
                        enumeration is EnumLayout and enumeration.ordered_by_fields and enumeration.generics.names.len() == 0 ? enumeration.name : '')
            if kind == '':
                continue
            let problem = self.records.order_problem(kind, self.empty_generics)
            if problem is OrderProblem:
                if record_layout is RecordLayout and self.invalid_order_field(node, node, record_layout):
                    return
                if enumeration is EnumLayout:
                    for variant in node.children:
                        let fields = self.records.get(enumeration.records.get(variant.value.split('.').get(1, variant.value), ''))
                        if fields is RecordLayout and self.invalid_order_field(node, variant, fields):
                            return
                let note = problem.note == '' ? 'The fields of the type do not have a finite order' : problem.note
                self.error(node.token, 'E0410', `'{node.value}' cannot derive Comparable`, note=note, help=problem.help)

    fn record_arithmetic_functions(self, node: Node, layout: RecordLayout, request: Node) -> list[Node]:
        let parameters = layout.generics.names
        let generics = parameters.len() == 0 ? '' : `[{', '.join(parameters)}]`
        let record_type = `GeneratedRecord{generics}`
        let name = request.value == 'Addable' ? 'add' : request.value == 'Subtractable' ? 'subtract' : 'negate'
        let names = {'derive_arithmetic': record_static_name(layout.source_name, name), 'GeneratedRecord': layout.source_name}
        let fields: list[string] = []
        for field in layout.fields:
            let refined = self.records.refinements.get(field.kind)
            let source = `left.{field.name}`
            let other = `right.{field.name}`
            if refined is RefinementLayout:
                let storage = refinement_storage(field.kind)
                source := `{storage}({source})`
                other := `{storage}({other})`
            let arguments = name == 'negate' ? '' : other
            let supplied = `({source}).{name}({arguments})`
            if refined is RefinementLayout:
                let parameter = `GeneratedRefinement{fields.len()}`
                let alias = record_static_name(layout.source_name, `{name}.refinement.{fields.len()}`)
                self.records.import_named_type(alias, field.kind, self.records)
                names.set(parameter, alias)
                supplied := `{parameter}({supplied})`
            fields.append(`{field.name}: {supplied}`)
        let operands = name == 'negate' ? `left: {record_type}` : `left: {record_type}, right: {record_type}`
        let lines = [`fn derive_arithmetic{generics}({operands}) -> {record_type}:`,
                     `    return {record_type} \{ {', '.join(fields)} \}`]
        let scanned = scan(lines)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(request.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += lines.len() + 1
        let generated = self.derived_source_node(parsed.nodes.get(0), names, {}, offset)
        if parameters.len() == 0:
            return [generated]
        let bounds = self.derived_parameters(node.children.get(0), layout.generics, request.value)
        let children = [generated.children.get(0), generated.children.get(1), generated.children.get(2), bounds, generated.children.get(4)]
        return [Node(generated.kind, generated.value, generated.token, children)]

    fn sqlite_row_functions(self, node: Node, layout: RecordLayout, request: Node) -> list[Node]:
        let library = self.modules.get('std.data.sqlite')
        if library is not ModuleExports:
            self.skip(request.token)
            return []
        let names: map[string, string] = {
            'row_from_sqlite': record_static_name(layout.source_name, 'from_row'),
            'GeneratedRecord': layout.source_name,
        }
        for internal, exposed in {'GeneratedRow': 'Row', 'GeneratedSqliteError': 'SqliteError'}:
            let kind = exposed == 'Row' ? library.named_types.get(exposed, '') : library.record_types.get(exposed, '')
            if kind == '':
                self.skip(request.token)
                return []
            let alias = `.derive.sqlite.{exposed}`
            names.set(internal, alias)
            self.records.import_named_type(alias, kind, library.layouts)
        let routines = ['column', 'field', 'bool_of', 'byte_of', 'int8_of', 'int32_of', 'int64_of',
                        'float32_of', 'float64_of', 'string_of', 'enum_of', 'bytes_of', 'checked']
        for source in routines:
            let signature = library.proof_functions.get(source)
            if signature is not Signature:
                self.skip(request.token)
                return []
            for kind in signature.parameter_types:
                self.records.import_type(kind, library.layouts)
            self.records.import_type(signature.return_type, library.layouts)
            let alias = `.derive.sqlite.{source}`
            names.set(`sqlite_{source}`, alias)
            self.imported_functions.set(alias, signature)
        let defaults: map[string, Node] = {}
        let lines: list[string] = []
        let fields: list[string] = []
        for column in node.children:
            if column.kind != 'RecordField':
                continue
            let declared = layout.field(column.value)
            if declared is not RecordField:
                self.skip(column.token)
                return []
            if column.children.get(0).kind != 'TypeAnnotation':
                self.error(column.token, 'E0410',
                           `Field '{layout.source_name}.{column.value}' needs a type, which decides what its column can have`)
                return []
            let read = self.sqlite_row_reader(declared.kind)
            if read == '':
                self.error(column.token, 'E0410', `'{layout.source_name}' cannot derive {request.value}: the field '{column.value}' does not have it`,
                           note=`SQLite has no value for the type {self.records.shown(declared.kind, source_types=true)}`)
                return []
            let index = fields.len()
            let name = `read_sqlite_field{index}`
            names.set(name, record_static_name(layout.source_name, `row_field{index}`))
            let type_name = `GeneratedColumn{index}`
            let type_alias = record_static_name(layout.source_name, `row_type{index}`)
            names.set(type_name, type_alias)
            self.records.import_named_type(type_alias, declared.kind, self.records)
            let optional = self.records.base(declared.kind) == 'Option'
            let source = optional ? self.records.arguments(declared.kind).get(0) : declared.kind
            let parameter = `GeneratedMember{index}`
            let refined = self.records.refinements.get(source)
            let refined_name = `GeneratedRefined{index}`
            if refined is RefinementLayout:
                let alias = record_static_name(layout.source_name, `row_refinement{index}`)
                self.records.import_named_type(alias, source, self.records)
                names.set(refined_name, alias)
            if read == 'enum_of':
                let alias = record_static_name(layout.source_name, `row_member{index}`)
                names.set(parameter, alias)
                self.records.import_named_type(alias, source, self.records)
            let converter = read == 'enum_of' ? `sqlite_{read}[{parameter}]` : `sqlite_{read}`
            let key = `'{column.value}'`
            lines.append(`fn {name}(row: GeneratedRow) -> Result[{type_name}, GeneratedSqliteError]:`)
            if declared.has_default:
                let default_name = `stored_default{index}`
                defaults.set(default_name, column.children.get(1))
                lines.append(`    if not ({key} in row):`)
                lines.append(`        return Ok({default_name})`)
            lines.append(`    let cell = try sqlite_column(row, {key})`)
            if optional:
                lines.append('    if cell is None:')
                lines.append('        return Ok(None)')
            if refined is RefinementLayout:
                lines.append(`    let unrefined = try sqlite_field({key}, {converter}(cell))`)
                lines.append(`    return Ok(try sqlite_field({key}, sqlite_checked({refined_name}.from(unrefined))))`)
            else:
                lines.append(`    return Ok(try sqlite_field({key}, {converter}(cell)))`)
            lines.append('')
            fields.append(`{column.value}: try {name}(row)`)
        lines.append(`fn row_from_sqlite(row: GeneratedRow) -> Result[GeneratedRecord, GeneratedSqliteError]:`)
        lines.append(`    return Ok(GeneratedRecord \{ {', '.join(fields)} \})`)
        let scanned = scan(lines)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(request.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += lines.len() + 1
        let functions: list[Node] = []
        for routine in parsed.nodes:
            functions.append(self.derived_source_node(routine, names, defaults, offset))
        return functions

    fn derived_source_node(self, node: Node, names: map[string, string], defaults: map[string, Node], offset: int64) -> Node:
        if node.kind == 'Identifier':
            let fallback = defaults.get(node.value)
            if fallback is Node:
                return fallback
        let children: list[Node] = []
        for child in node.children:
            children.append(self.derived_source_node(child, names, defaults, offset))
        let name = node.kind in ['CallExpression', 'IndexedCall', 'Identifier', 'FunctionDeclaration', 'TypeAnnotation', 'RecordLiteral', 'ClassMemberAccess'] ? names.get(node.value, node.value) : node.value
        let token = Token { ...node.token, line: node.token.line + offset }
        return Node(node.kind, name, token, children)

    fn sqlite_row_reader(self, kind: string) -> string:
        let member = self.records.base(kind) == 'Option' ? self.records.arguments(kind).get(0) : kind
        let value = refinement_storage(member)
        if value in ['bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']:
            return `{value}_of`
        if value == 'list[byte]':
            return 'bytes_of'
        let enumeration = self.records.enum_type(value)
        if enumeration is EnumLayout and enumeration.generics.names.len() == 0:
            for name in enumeration.variants:
                let variant = self.records.get(enumeration.records.get(name, ''))
                if variant is not RecordLayout or variant.fields.len() != 0:
                    return ''
            return 'enum_of'
        return ''
