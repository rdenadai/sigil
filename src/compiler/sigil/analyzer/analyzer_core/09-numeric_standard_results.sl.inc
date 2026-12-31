    fn float64_standard_module(self, module_name: string) -> bool:
        return module_name in ['std.numbers.stats', 'std.numbers.series', 'std.numbers.linalg', 'std.numbers.cluster']

    fn numeric_standard_call_result(self, signature: Signature, bound: list[int64], actual: list[string]) -> string:
        let returns = signature.return_type
        let decisive: list[string] = []
        if signature.module_name == 'std.numbers.series':
            if signature.name == 'interpolate':
                decisive := ['at']
            else if signature.name in ['differences', 'moving_average', 'convolve', 'correlate']:
                decisive := ['values']
        else if signature.module_name == 'std.numbers.linalg':
            if signature.name in ['solve', 'least_squares']:
                decisive := ['a', 'b']
            else if signature.name == 'inverse':
                decisive := ['a']
        if decisive.len() == 0:
            return returns
        let result = self.records.base(returns) == 'Result'
        let choices = result ? self.records.arguments(returns).get(0) : returns
        let first = ''
        let narrow = self.records.apply_type('Matrix', ['float32'])
        let stays_narrow = self.records.arguments(choices).contains(narrow)
        for name in decisive:
            let kind = ''
            for index in 0..signature.parameters.len():
                if signature.parameters.get(index).value == name:
                    let selected = bound.get(index)
                    if selected >= 0:
                        kind := actual.get(selected)
                    break
            if kind in ['', 'Unknown'] or kind.starts_with('$') or self.records.base(kind) == 'Union' or self.records.junction(kind):
                return returns
            if first == '':
                first := kind
            stays_narrow := stays_narrow and kind == narrow
        let member = 'float64'
        let family = self.records.base(first)
        if family == 'list':
            member := self.records.apply_type('list', ['float64'])
        else if family == 'Matrix':
            member := stays_narrow ? narrow : self.records.apply_type('Matrix', ['float64'])
        if not self.records.arguments(choices).contains(member):
            return returns
        return result ? self.records.apply_type('Result', [member, self.records.arguments(returns).get(1)]) : member
