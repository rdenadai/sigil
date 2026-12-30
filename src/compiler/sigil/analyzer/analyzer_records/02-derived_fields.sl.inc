    pub fn projected_derived_fields(self, kind: string, owner: ClassLayout) -> list[DerivedField]:
        let fields: list[DerivedField] = []
        for name in owner.derived_fields:
            for ancestor in owner.order:
                let holder = self.class_layouts.get(ancestor)
                if holder is not ClassLayout:
                    continue
                let field = holder.fields.get(name)
                if field is ClassField:
                    let bindings = self.class_bindings(self.class_as(kind, holder.name))
                    fields.append(DerivedField { owner: holder.node.value, name: name,
                        kind: self.substitute(field.kind, bindings), open: field.kind.contains('$') })
                    break
        return fields

    pub fn derived_arithmetic_problem(self, kind: string, owner: ClassLayout, method: ClassMethod,
                                      active: GenericParameters) -> string:
        if method.derived not in ['Addable', 'Subtractable', 'Negatable']:
            return ''
        let key = `{kind}.{method.signature.name}`
        if not self.checking_arithmetic.add(key):
            return ''
        let reason = ''
        for field in self.projected_derived_fields(kind, owner):
            if self.value_conformance(field.kind, method.derived, active) != '':
                let shown = self.shown(field.kind, source_types=true)
                reason := `Field '{field.owner}.{field.name}': Values of type {shown} have no '{method.signature.name}'`
                break
        let _ = self.checking_arithmetic.remove(key)
        return reason

    pub fn derived_hash_problem(self, kind: string, owner: ClassLayout, active: GenericParameters,
                                depth: int64 = 0, open_field: bool = true) -> string:
        let method = owner.methods.get('hash')
        if method is not ClassMethod or method.derived != 'Hashable':
            return ''
        for field in self.projected_derived_fields(kind, owner):
            if not self.hashable(field.kind, active, depth + 1, open_field):
                let shown = self.shown(field.kind, source_types=true)
                return `Field '{field.owner}.{field.name}': Values of type {shown} cannot be hashed`
        return ''
