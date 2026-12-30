    # Rebuild the typed container without changing a constant shared by other
    # uses. Each leaf carries its own proof or a pending runtime check.
    fn place_constant_part(self, node: Node, target: string, value: ConstantValue,
                           depth: int64) -> Option[ConstantValue]:
        if depth > 128:
            return None
        if target == value.kind:
            return value
        let family = self.records.base(target)
        let parts = self.records.arguments(target)
        if family == 'Option' and self.records.base(value.kind) != 'Option':
            if value.kind == 'none':
                return ConstantValue(target)
            let placed = self.place_constant_part(node, parts.get(0), value, depth + 1)
            return placed is ConstantValue ? ConstantValue(target, items=[placed]) : None
        if family == 'Union':
            let payload = self.records.base(value.kind) == 'Union' and value.items.len() == 1 ? value.items.get(0) : value
            let selected = ''
            for member in parts:
                if self.embedded_type(member) == payload.kind:
                    if selected != '':
                        return None
                    selected := member
            if selected == '':
                return None
            let placed = self.place_constant_part(node, selected, payload, depth + 1)
            return placed is ConstantValue ? ConstantValue(target, items=[placed]) : None
        let refinement = self.records.refinements.get(target)
        if refinement is RefinementLayout:
            let raw = refinement_storage(target)
            if value.kind != raw and not (integer_type(value.kind) and integer_type(raw)):
                return None
            let scalar = match constant_cast(raw, value):
                Ok(converted) => converted
                Err(_) => None
            if scalar is not ConstantValue:
                return None
            let leaf = ConstantValue(target, scalar.number, scalar.real, scalar.text)
            let proven = true
            let current: Option[RefinementLayout] = refinement
            loop current is RefinementLayout:
                let result = self.refinement_constant_proof(current, scalar)
                if result is bool and not result:
                    let clause = current.clause == '' ? self.refinement_clause_text(current.node) : current.clause
                    let spelling = self.refinement_constant_description(scalar)
                    self.error(node.token, 'E0401', `{spelling} is not a valid {refinement.source_name}: requires {clause}`)
                    return None
                proven := proven and result is bool
                current := self.records.refinements.get(current.parent)
            if proven:
                leaf.proven_refinement := target
            return leaf
        if self.embedded_type(target) != value.kind:
            return None
        let types: list[string] = []
        if family in ['list', 'array', 'set', 'map', 'tuple', 'tuple...', 'Option']:
            for index in 0..value.items.len():
                let part = family == 'tuple' ? index : family == 'map' ? index % 2 : 0
                if part >= parts.len():
                    return None
                types.append(parts.get(part))
        else:
            let layout = self.records.get(family)
            let enumeration = self.records.enum_type(target)
            let arguments = parts
            if enumeration is EnumLayout:
                let solved = self.records.variant_arguments(enumeration, value.variant, target)
                if solved is None:
                    return None
                arguments := solved ?? []
                layout := self.records.get(enumeration.records.get(value.variant, ''))
            if layout is not RecordLayout or value.fields.len() != value.items.len():
                return None
            let bindings = self.records.bindings(layout, self.records.apply_type(layout.name, arguments), true)
            for name in value.fields:
                let field = layout.field(name)
                if field is not RecordField:
                    return None
                types.append(self.records.substitute(field.kind, bindings))
        let items: list[ConstantValue] = []
        for index in 0..types.len():
            let child = self.place_constant_part(node, types.get(index), value.items.get(index), depth + 1)
            if child is not ConstantValue:
                return None
            items.append(child)
        return ConstantValue(target, items=items, fields=value.fields, variant=value.variant, frozen=value.frozen)
