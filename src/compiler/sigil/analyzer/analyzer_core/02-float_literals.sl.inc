    fn float_literal_type(self, node: Node, expected: string) -> string:
        let target = expected in ['@wide-float', JSON_TYPE] ? 'float64' : expected
        let family = self.records.base(target)
        if family in ['Option', 'Union']:
            let floats: list[string] = []
            for part in self.records.arguments(target):
                if floating_type(part):
                    floats.append(part)
            target := floats.len() == 1 ? floats.get(0) : ''
        let kind = target == 'float64' ? 'float64' : 'float32'
        if not finite_decimal(node.value) and not fitting_decimal(node.value, kind):
            self.large_floats.set(purity_site(node), LargeFloat {
                token: node.token, spelling: node.value, kind: kind, explicit: floating_type(target),
            })
        return kind

    fn retype_large_float(self, node: Node, kind: string) -> None:
        let key = purity_site(node)
        let previous = self.large_floats.get(key)
        if previous is LargeFloat and previous.kind != kind:
            self.large_floats.set(key, LargeFloat { ...previous, kind: kind })

    fn report_large_floats(self) -> None:
        for entry in self.large_floats.values():
            if fitting_decimal(entry.spelling, entry.kind):
                continue
            let can_widen = entry.kind == 'float32' and not entry.explicit and fitting_decimal(entry.spelling, 'float64')
            let note = can_widen ? 'A float literal is a float32 where nothing expects a float64' : ''
            let backtick = '`'
            let help = can_widen ? `Write {backtick}float64({entry.spelling}){backtick}, or annotate the type as float64` : ''
            self.error(entry.token, 'E0380', `Value {entry.spelling} out of range for {entry.kind}`, note=note, help=help)
