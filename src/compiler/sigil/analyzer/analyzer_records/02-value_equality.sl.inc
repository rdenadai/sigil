    fn core_equality_name(self, name: string) -> string:
        if name == CORE_EQUATABLE or name == 'Equatable' and self.protocols.get(name) is None:
            return 'Equatable'
        if name == CORE_HASHABLE or name == 'Hashable' and self.protocols.get(name) is None:
            return 'Hashable'
        return ''

    pub fn is_equality_requirement(self, member: ClassMethod) -> bool:
        let signature = member.signature
        if member.is_static or signature.asynchronous or signature.generics.names.len() != 0:
            return false
        if signature.name == 'hash':
            return signature.parameter_types.len() == 0 and signature.return_type == 'int64'
        return (signature.name == 'equals' and signature.parameter_types == ['$Self'] and
                signature.parameters.get(0).value == 'other' and signature.return_type == 'bool')

    pub fn provides_equality_requirements(self, kind: string, layout: RecordLayout, active: GenericParameters) -> bool:
        if layout.methods.len() == 0 or not self.equatable_value(kind):
            return false
        for method in layout.methods.values():
            if not self.is_equality_requirement(method) or method.signature.name == 'hash' and not self.hashable(kind, active, 0):
                return false
        return true

    pub fn equatable_value(self, kind: string) -> bool:
        if self.holds_task(kind) or self.is_callable_kind(kind) or self.base(kind) in ['Iterator', 'any', 'all']:
            return false
        return self.equatable_components(kind, {})

    fn equatable_components(self, kind: string, seen: set[string]) -> bool:
        if not seen.add(kind) or self.specialization_grows(kind):
            return true
        let owner = self.root_method(kind, 'equals')
        if owner is ClassLayout:
            let method = owner.methods.get('equals')
            return method is ClassMethod and not method.signature.blocking and self.has_core_method(kind, 'equals')
        let layout = self.get(kind)
        if layout is RecordLayout:
            let bindings = self.bindings(layout, kind)
            for field in layout.fields:
                if not self.equatable_components(self.substitute(field.kind, bindings), seen):
                    return false
        else if self.base(kind) in ['array', 'list', 'set', 'map', 'Option', 'Result', 'Union', 'tuple', 'tuple...']:
            for part in self.arguments(kind):
                if not self.equatable_components(part, seen):
                    return false
        return true
