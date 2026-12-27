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
