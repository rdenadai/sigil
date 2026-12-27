    fn record_default_functions(self, node: Node, layout: RecordLayout, request: Node) -> list[Node]:
        if layout.generics.names.len() != 0:
            self.skip(request.token)
            return []
        let names = {'default_record': record_static_name(layout.source_name, 'default'), 'GeneratedRecord': layout.source_name}
        let defaults: map[string, Node] = {}
        let properties: list[string] = []
        for field in layout.fields:
            if not field.has_default:
                let name = `default_field{properties.len()}`
                defaults.set(name, Node('DerivedDefaultValue', field.kind, node.token, []))
                properties.append(`{field.name}: {name}`)
        let lines = ['fn default_record() -> GeneratedRecord:',
                     `    return GeneratedRecord \{ {', '.join(properties)} \}`]
        let scanned = scan(lines)
        let parsed = Parser(scanned.tokens).parse()
        if scanned.errors.len() != 0 or parsed.errors.len() != 0:
            self.skip(request.token)
            return []
        let offset = self.exports.contract_lines.len() + self.generated_positions
        self.generated_positions += lines.len() + 1
        return [self.derived_source_node(parsed.nodes.get(0), names, defaults, offset)]
