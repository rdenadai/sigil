    # src/analyzer/open_literals.py. The expression is visited once in its
    # lexical scope. Fill its annotation slots when all arms are known.
    fn close_literal(self, node: Node, target: string) -> None:
        # A list spread is annotated with its source list, but the element
        # participates in the surrounding join. Close the source itself.
        if node.kind == 'SpreadExpression':
            let source = node.children.get(0)
            let original = self.open_literals.get(self.open_literal_site(source), '')
            if original != '':
                let shape = self.records.base(original)
                let desired = self.records.apply_type(shape, [target])
                self.close_literal(source, desired)
                self.place_enum_choice(node, self.records.apply_type('list', [target]))
            return
        let site = self.open_literal_site(node)
        let kind = self.open_literals.get(site, '')
        if kind == '':
            return
        let place = target
        loop self.records.base(place) == 'Option' and self.records.base(kind) != 'Option':
            place := self.records.arguments(place).get(0)
        let closed = self.close_type(kind, place)
        if self.is_open(closed):
            return
        self.open_literals.remove(site)
        self.place_enum_choice(node, closed)
        let parts = self.records.arguments(closed)
        if node.kind == 'RecordLiteral':
            let layout = self.records.get(closed)
            let concrete = closed
            let enumeration = self.records.enum_type(closed)
            if enumeration is EnumLayout:
                layout := self.records.get(node.value)
                if layout is RecordLayout:
                    let path = layout.source_name.split('.')
                    let solved = self.records.variant_arguments(enumeration, path.get(path.len() - 1), closed)
                    if solved is not list[string]:
                        return
                    concrete := self.records.apply_type(layout.name, solved)
            if layout is RecordLayout:
                let bindings = self.records.bindings(layout, concrete)
                for argument in node.children:
                    let field = layout.field(argument.value)
                    if field is RecordField and argument.kind == 'NamedArgument':
                        self.close_literal(argument.children.get(0), self.records.substitute(field.kind, bindings))
        else if node.kind == 'MatchExpression':
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                self.close_literal(arm.children.get(arm.children.len() - 1), closed)
        else if node.kind == 'TernaryExpression':
            self.close_literal(node.children.get(1), closed)
            self.close_literal(node.children.get(2), closed)
        else if node.kind == 'CoalesceExpression':
            self.close_literal(node.children.get(0), self.records.apply_type('Option', [closed]))
            self.close_literal(node.children.get(1), closed)
        else if node.kind == 'MapLiteral' and parts.len() == 2:
            for entry in node.children:
                self.close_literal(entry.children.get(0), parts.get(0))
                self.close_literal(entry.children.get(1), parts.get(1))
        else if node.kind == 'TupleLiteral' and parts.len() == node.children.len():
            for index in 0..parts.len():
                self.close_literal(node.children.get(index), parts.get(index))
        else if node.kind in ['ListLiteral', 'SetLiteral', 'ArrayLiteral'] and parts.len() > 0:
            for child in node.children:
                self.close_literal(child, parts.get(0))
        else if node.kind in ['Parenthesized', 'NamedArgument']:
            self.close_literal(node.children.get(0), closed)
        else if node.kind == 'CallExpression' and node.value in ['Ok', 'Err'] and parts.len() == 2:
            for child in node.children:
                self.close_literal(child, parts.get(node.value == 'Ok' ? 0 : 1))

    fn open_literal_site(self, node: Node) -> string:
        return `{node.kind}:{node.token.line}:{node.token.column}`

    fn reject_open_literal(self, node: Node, name: string, fitting: list[string]) -> bool:
        if node.kind in ['ListLiteral', 'ArrayLiteral', 'SetLiteral', 'MapLiteral'] and node.children.len() == 0 and self.open_literals.contains(self.open_literal_site(node)):
            let text = node.kind == 'ListLiteral' ? '[]' : node.kind == 'ArrayLiteral' ? '![]' : '{}'
            let example = text == '[]' ? 'list[int32]' : text == '![]' ? 'array[int32, 0]' : 'map[string, int32]'
            let message = name == '' ? `Cannot infer the type of '{text}'` : `Cannot infer the type of '{name}' from an empty literal`
            let note = fitting.len() < 2 ? '' : ''.join(['It fits ', ' and '.join(fitting)])
            let advice = ''.join(['Give it a type, as in `let empty: ', example, ' = ', text, '`'])
            self.error(node.token, 'E0373', message, note=note, help=advice)
            return true
        let reported = false
        for child in node.children:
            if self.reject_open_literal(child, name, fitting):
                if name != '':
                    return true
                reported := true
        return reported

    fn close_open_arms(self, values: list[Node], kinds: list[string]) -> None:
        let any_open = false
        for kind in kinds:
            if self.is_open(kind):
                any_open := true
                break
        if not any_open:
            return
        # A variant may supply the missing element of a sibling whose
        # other parameter is the only evidence for the whole expression.
        if kinds.len() > 1 and self.records.enum_type(kinds.get(0)) is EnumLayout:
            let joined = kinds.get(0)
            for index in 1..kinds.len():
                joined := self.join_enum_choices(joined, kinds.get(index))
                if joined == '':
                    break
            if joined != '' and not self.is_open(joined) and not self.records.has_open_enum(joined):
                for index in 0..kinds.len():
                    self.close_literal(values.get(index), joined)
                    self.place_enum_choice(values.get(index), joined)
                    kinds.set(index, joined)
                return
        let waiting: list[string] = []
        let choices = self.common_open_types(kinds, waiting)
        for index in 0..kinds.len():
            let kind = kinds.get(index)
            if self.is_open(kind):
                # A broader hole inherits the constraints of compatible
                # partial siblings before looking for a closed candidate.
                let merged = kind
                for sibling in waiting:
                    if self.is_open(sibling):
                        let candidate = self.close_type(merged, sibling)
                        if candidate == self.close_type(sibling, merged):
                            merged := candidate
                let fitting = self.fitting_open_types(merged, choices)
                if fitting.len() == 1:
                    let closed = self.close_type(kind, fitting.get(0))
                    self.close_literal(values.get(index), closed)
                    kinds.set(index, closed)
