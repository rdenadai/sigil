    fn record_static_methods(self, layout: RecordLayout, actual: string, required: RecordLayout, contract: string) -> bool:
        let expected = self.protocol_bindings(required, contract, actual)
        let bindings = self.bindings(layout, actual)
        for name, method in required.methods:
            let implemented = layout.static_methods.get(name)
            if not method.is_static or implemented is not Signature:
                return false
            let wanted = method.signature
            if implemented.generics.names.len() != 0 or implemented.blocking and not wanted.blocking:
                return false
            if implemented.parameters.len() != wanted.parameters.len():
                return false
            for index in 0..wanted.parameters.len():
                let given = self.substitute(implemented.parameter_types.get(index), bindings)
                let expected_kind = self.substitute(wanted.parameter_types.get(index), expected)
                if given != expected_kind or implemented.parameters.get(index).value != wanted.parameters.get(index).value:
                    return false
            if self.substitute(implemented.return_type, bindings) != self.substitute(wanted.return_type, expected):
                return false
        return true

    # Default depends on the concrete fields, not on every type argument.
    # Empty arrays and fields with an initializer do not ask their element
    # type for a value.
    fn aggregate_default(self, kind: string, active: GenericParameters, pending: set[string]) -> string:
        let base = self.base(kind)
        let layout = self.get(kind)
        let parts: list[string] = []
        if base == 'array':
            let arguments = self.arguments(kind)
            if arguments.get(1) != '0':
                parts.append(arguments.get(0))
        else if base == 'tuple':
            parts := self.arguments(kind)
        else if layout is RecordLayout and layout.static_methods.get('default') is Signature:
            let resolved = self.bindings(layout, kind)
            for field in layout.fields:
                if not field.has_default:
                    parts.append(self.substitute(field.kind, resolved))
        else:
            return self.conformance(kind, CORE_DEFAULT, active)
        if pending.len() >= 64 or pending.contains(kind):
            return bound_failure(self.shown(kind), CORE_DEFAULT)
        pending.add(kind)
        for part in parts:
            let problem = self.aggregate_default(part, active, pending)
            if problem != '':
                return problem
        pending.remove(kind)
        return ''
