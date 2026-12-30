    fn record_default_functions(self, node: Node, layout: RecordLayout, request: Node) -> list[Node]:
        let parameters = layout.generics.names
        let generics = parameters.len() == 0 ? '' : `[{', '.join(parameters)}]`
        let record_type = `GeneratedRecord{generics}`
        let names = {'default_record': record_static_name(layout.source_name, 'default'), 'GeneratedRecord': layout.source_name}
        let defaults: map[string, Node] = {}
        let properties: list[string] = []
        for field in layout.fields:
            if not field.has_default:
                let name = `default_field{properties.len()}`
                for declaration in node.children:
                    if declaration.kind == 'RecordField' and declaration.value == field.name:
                        let source = Node('RecordField', field.name, declaration.token, [])
                        let owner = Node('RecordName', layout.source_name, node.token, [])
                        defaults.set(name, Node('DerivedDefaultValue', field.kind, declaration.token, [owner, source]))
                        break
                properties.append(`{field.name}: {name}`)
        let lines = [`fn default_record{generics}() -> {record_type}:`,
                     `    return {record_type} \{ {', '.join(properties)} \}`]
        let scanned = scan(lines)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(request.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += lines.len() + 1
        let generated = self.derived_source_node(parsed.nodes.get(0), names, defaults, offset)
        if parameters.len() == 0:
            return [generated]
        let bounds = self.derived_parameters(node.children.get(0), layout.generics, request.value)
        let children = [generated.children.get(0), generated.children.get(1), generated.children.get(2), bounds, generated.children.get(4)]
        return [Node(generated.kind, generated.value, generated.token, children)]
