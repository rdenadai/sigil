    fn define_enum_variant(self, node: Node, enumeration: EnumLayout, layout: RecordLayout) -> None:
        let children: list[Node] = []
        let result = ''
        for child in node.children:
            if child.kind != 'VariantResult':
                children.append(child)
                continue
            let annotation = child.children.get(0)
            let owner = enumeration.source_name
            let parameters = enumeration.generics.names
            if parameters.len() == 0:
                self.error(node.token, 'E0435', `Variant '{node.value}' has a result type, and enum '{owner}' has no type parameters`,
                           help='Remove the `->` and the type after it')
                return
            if annotation.value != owner or annotation.children.len() == 0:
                let whole = `{owner}[{', '.join(parameters)}]`
                self.error(node.token, 'E0435', `Variant '{node.value}' must build its own enum`,
                           help=''.join(['Write `-> ', whole, '` with a type in the place of a parameter']))
                return
            result := self.annotation(annotation, layout.generics)
            if result == '':
                return
            let hidden = self.ambiguous_result_part(result)
            if hidden != '':
                let callable_part = self.records.is_callable_kind(hidden)
                let shown = callable_part ? 'a function type' : self.records.shown(hidden, source_types=true)
                let reason = callable_part ? 'function type' : shown
                self.error(node.token, 'E0435', `The result type of '{node.value}' has {shown}, which does not say what its type parameters are`,
                           note=`Two different types can give the same {reason}`,
                           help='Use a list, a tuple, a record or another type that holds its parts at fixed places')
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
            for index in 0..enumeration.generics.names.len():
                let variable = enumeration.generics.names.get(index)
                if variables.contains(variable) and not used.contains(variable):
                    let instead = self.records.shown(self.records.arguments(result).get(index), source_types=true)
                    self.error(layout.token, 'E0435', `Field '{field.name}' of '{node.value}' uses {variable}, which its result type leaves out`,
                               note=`The type of such a value does not say what {variable} is, so no match could read the field`,
                               help=`Use {instead} in the field, or {variable} in the result type`)
                    return
        let path = node.value.split('.')
        enumeration.variant_results.set(path.get(path.len() - 1), result)

    fn ambiguous_result_part(self, kind: string) -> string:
        if not kind.contains('$'):
            return ''
        if self.records.base(kind) in ['Union', 'any', 'all'] or self.records.is_callable_kind(kind):
            return kind
        for argument in self.records.arguments(kind):
            let hidden = self.ambiguous_result_part(argument)
            if hidden != '':
                return hidden
        return ''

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
            let built = result.contains('Unknown') ? enumeration.variant_results.get(variant, result) : result
            let actual = self.records.shown(built, source_types=true)
            let wanted = self.records.shown(expected, source_types=true)
            self.error(token, 'E0300', `{enumeration.source_name}.{variant} builds {actual}, expected {wanted}`)
            return false
        return true
