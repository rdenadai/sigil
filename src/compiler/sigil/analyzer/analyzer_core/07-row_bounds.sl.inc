    fn signature_row_tail(self, annotation: Node) -> Option[Node]:
        if annotation.value == '<row>' and annotation.children.len() != 0:
            let last = annotation.children.get(annotation.children.len() - 1)
            if last.kind == 'RowTail' and last.value != '':
                return last
        return None

    fn register_signature_rows(self, node: Node, names: set[string], generics: GenericParameters) -> None:
        let tail = self.signature_row_tail(node)
        if tail is Node and names.contains(tail.value):
            let parameter = generics.aliases.get(tail.value, tail.value)
            let fields: list[Node] = []
            for field in node.children:
                fields.append(field.kind == 'RowTail' ? Node(field.kind, '', field.token, []) : field)
            let anonymous = Node(node.kind, node.value, node.token, fields)
            let bound = self.annotation(anonymous, generics)
            if bound != '':
                let existing = generics.bounds.get(parameter)
                if existing is list[string] and existing != [bound]:
                    let first = self.records.shown(existing.get(0), source_types=true)
                    let second = self.records.shown(bound, source_types=true)
                    self.error(node.token, 'E0314', `Every '...{tail.value}' tail must list the same fields, got {first} and {second}`)
                else:
                    generics.bounds.set(parameter, [bound])
            return
        for child in node.children:
            self.register_signature_rows(child, names, generics)

    fn function_row_bounds(self, header: Node, params: Node, returns: Node, generics: GenericParameters) -> None:
        let names: set[string] = {}
        for parameter in header.children:
            if parameter.children.len() == 1 and parameter.children.get(0).value == 'row':
                names.add(parameter.value)
        if names.len() == 0:
            return
        for result in returns.children:
            self.register_signature_rows(result, names, generics)
        for param in params.children:
            if param.children.len() != 0:
                self.register_signature_rows(param.children.get(0), names, generics)
        for parameter in header.children:
            let name = parameter.value
            if names.contains(name) and not generics.bounds.contains(generics.aliases.get(name, name)):
                self.error(header.token, 'E0314', `Row type parameter '{name}' must appear as a row tail '...{name}' in the signature`)

    fn rewrite_signature_row(self, node: Node, generics: GenericParameters) -> Node:
        let tail = self.signature_row_tail(node)
        if tail is Node:
            let name = generics.aliases.get(tail.value, tail.value)
            let bounds = generics.bounds.get(name, [])
            if bounds.len() == 1 and bounds.get(0).starts_with('.row.'):
                return Node('TypeAnnotation', tail.value, node.token, [])
        if node.children.len() == 0:
            return node
        let changed = false
        let parts: list[Node] = []
        for child in node.children:
            let replacement = self.rewrite_signature_row(child, generics)
            changed := changed or replacement is not child
            parts.append(replacement)
        return changed ? Node(node.kind, node.value, node.token, parts) : node

    fn bound_row_field(self, kind: string, name: string) -> Option[RecordField]:
        if not kind.starts_with('$'):
            return None
        for bound in self.active_generics.bounds.get(kind.slice(1, kind.len()), []):
            if bound.starts_with('.row.'):
                let layout = self.records.protocol_layout(bound)
                if layout is RecordLayout:
                    return layout.field(name)
        return None

    fn reject_row_fields(self, node: Node, owner: string) -> bool:
        if node.kind == 'TypeAnnotation' and node.value == '<row>':
            self.error(Token { ...node.token, end_column: 0 }, 'E0312', `Row types are not allowed in {owner} fields`,
                       help='Use a named protocol for the field, or a record type')
            return true
        let found = false
        for child in node.children:
            if self.reject_row_fields(child, owner):
                found := true
        return found

    fn mutates_row_field(self, member: Node, family: string) -> bool:
        if member.children.len() != 1 or family not in ['list', 'set', 'map', 'array']:
            return false
        let child = member.children.get(0)
        if child.kind != 'CallExpression' or not mutates_collection(child.value):
            return false
        self.error(member.token, 'E0366', `Cannot mutate constant {family} '{member.value}'`)
        return true
