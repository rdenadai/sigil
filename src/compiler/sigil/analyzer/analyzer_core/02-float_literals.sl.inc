    fn floating_literal_target(self, expected: string) -> string:
        let target = expected
        loop target != JSON_TYPE and self.records.base(target) == 'Option':
            target := self.records.arguments(target).get(0)
        if target in ['@wide-float', JSON_TYPE]:
            return 'float64'
        if self.records.base(target) == 'Union':
            let members = self.records.arguments(target)
            return members.contains('float32') ? 'float32' : members.contains('float64') ? 'float64' : ''
        return target

    fn float_literal_type(self, node: Node, expected: string) -> string:
        let target = self.floating_literal_target(expected)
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

    # Re-evaluate only literal arithmetic, never an expression with effects.
    # Codegen normally retains the first unqualified annotation at a site.
    # Mark the revised nodes as numeric placements so the final precision
    # reaches every operand, including literals inside a parenthesized pipe.
    fn widen_float_arithmetic(self, node: Node) -> bool:
        let old_pipe = self.pipe_input
        self.pipe_input := None
        let start = self.annotations.len()
        let actual = self.expression_type(node, '@wide-float')
        self.pipe_input := old_pipe
        if actual != 'float64':
            return false
        for index in start..self.annotations.len():
            let part = self.annotations.get(index)
            if part.inferred == 'float64' and part.reference_module == '':
                self.annotations.set(index, Annotation { ...part, reference_module: '@junction-number' })
        return true
