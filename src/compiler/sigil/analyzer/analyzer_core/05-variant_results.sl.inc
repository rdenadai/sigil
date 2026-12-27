    fn define_enum_variant(self, node: Node, enumeration: EnumLayout, layout: RecordLayout) -> None:
        let children: list[Node] = []
        let result = ''
        for child in node.children:
            if child.kind != 'VariantResult':
                children.append(child)
                continue
            let annotation = child.children.get(0)
            result := self.annotation(annotation, layout.generics)
            if result == '':
                return
            if self.records.base(result) != enumeration.name or enumeration.generics.names.len() == 0:
                self.error(annotation.token, 'E0435', `The result of '{node.value}' must be the enum '{enumeration.source_name}' applied to its arguments`)
                return
            if not self.gadt_result_parameters(result):
                self.error(annotation.token, 'E0435', 'An enum result type cannot hide its parameters in a union, a junction or a function type')
                return
        let fields = result == '' ? node : Node(node.kind, node.value, node.token, children)
        self.define_record(fields, layout)
        if result == '':
            return
        let used: set[string] = {}
        self.gadt_parameters(result, used)
        for field in layout.fields:
            let variables: set[string] = {}
            self.gadt_parameters(field.kind, variables)
            for variable in variables:
                if not used.contains(variable):
                    self.error(layout.token, 'E0435', `Type parameter '{variable}' in field '{field.name}' must appear in the result of '{node.value}'`)
                    return
        let path = node.value.split('.')
        enumeration.variant_results.set(path.get(path.len() - 1), result)

    fn gadt_result_parameters(self, kind: string) -> bool:
        if not kind.contains('$'):
            return true
        if self.records.base(kind) in ['Union', 'any', 'all'] or self.records.is_callable_kind(kind):
            return false
        for argument in self.records.arguments(kind):
            if not self.gadt_result_parameters(argument):
                return false
        return true

    fn gadt_parameters(self, template: string, found: set[string]) -> None:
        if template.starts_with('$'):
            found.add(template.slice(1, template.len()))
        else:
            for part in self.records.arguments(template):
                self.gadt_parameters(part, found)

    fn check_variant_destination(self, enumeration: EnumLayout, variant: string, result: string,
                                 expected: string, token: Token) -> bool:
        if (expected != '' and not expected.contains('$') and enumeration.variant_results.contains(variant) and
            not self.records.accepts(expected, result)):
            let actual = self.records.shown(result, source_types=true)
            let wanted = self.records.shown(expected, source_types=true)
            self.error(token, 'E0300', `{enumeration.source_name}.{variant} builds {actual}, expected {wanted}`)
            return false
        return true
