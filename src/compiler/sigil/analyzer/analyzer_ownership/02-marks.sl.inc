    fn finishing_methods(self, kind: string) -> list[string]:
        let names: list[string] = []
        let layout = self.records.class_layouts.get(self.records.base(kind))
        if layout is ClassLayout:
            for ancestor in layout.order:
                let owner = self.records.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    for name in owner.methods.keys():
                        let method = owner.methods.get(name)
                        if method is ClassMethod and method.signature.finish_parameter == 'self' and not names.contains(name):
                            names.append(name)
        if kind.starts_with('$'):
            return names
        for required in self.owned_protocols(kind):
            for name in required.methods.keys():
                let method = required.methods.get(name)
                if method is ClassMethod and method.signature.finish_parameter == 'self' and not names.contains(name):
                    names.append(name)
        return names

    fn listed(self, names: list[string]) -> string:
        let wrapped: list[string] = []
        for name in names:
            wrapped.append(''.join(['`', name, '`']))
        let last = wrapped.pop() ?? ''
        return wrapped.len() == 0 ? last : `{', '.join(wrapped)} or {last}`

    fn member_advice(self, place: OwnedPlace) -> string:
        let text = ''.join(['Use a plain `let`, and a `match` that passes the value to a function which declares it `', place.word, '`'])
        if self.records.base(place.kind) == 'Option':
            let names: list[string] = []
            for name in self.finishing_methods(self.records.arguments(place.kind).get(0)):
                names.append(`?.{name}`)
            if names.len() != 0:
                return `Call {self.listed(names)}. Or u{text.slice(1, text.len())}`
        return text
