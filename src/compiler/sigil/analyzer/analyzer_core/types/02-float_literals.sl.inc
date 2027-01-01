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

    # A storage declaration pins a literal's type. A comparison or
    # a lambda expression can instead suggest choosing float64.
    fn mark_float_placement(self, node: Node, declared: bool) -> None:
        if self.large_floats.len() != 0 and node.kind == 'FloatLiteral':
            let key = purity_site(node)
            let entry = self.large_floats.get(key)
            if entry is LargeFloat:
                self.large_floats.set(key, LargeFloat { ...entry, explicit: declared })

    fn report_large_floats(self) -> None:
        let reported: set[string] = {}
        for entry in self.large_floats.values():
            if fitting_decimal(entry.spelling, entry.kind):
                continue
            let site = `{entry.token.line}:{entry.token.column}`
            if site in reported:
                continue
            reported.add(site)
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

    fn large_integer_type(self, node: Node, expected: string) -> string:
        let kind = self.floating_literal_target(expected)
        if not floating_type(kind):
            # The reference decodes ordinary decimal literals before
            # checking int64. Its integer decoder rejects more than 4300
            # significant digits without first rendering the number.
            let digits = node.value.replace('_', '')
            let first: int64 = 0
            for digit in digits:
                if int64(digit) != 48:
                    break
                first += 1
            let significant = digits.slice(first, digits.len())
            if significant.len() <= 4300 and digits.slice(0, 2).lower() not in ['0x', '0b', '0o']:
                self.error(node.token, 'E0380', `Value {significant} out of range for int64`)
            else:
                self.error(node.token, 'E0380', 'Integer literal is out of range')
            return ''
        let spelling = node.value
        if spelling.slice(0, 2).lower() in ['0x', '0b', '0o']:
            let bits = prefixed_component_bits(spelling)
            # Halfway between the largest finite float32 and 2**128
            # the round-to-nearest result is already infinity.
            if bits is int64 and (kind == 'float64' or bits < 0x47effffff0000000):
                return kind
        else if fitting_decimal(spelling, kind):
            return kind
        self.error(node.token, 'E0380', `Value {spelling} out of range for {kind}`)
        return ''

    # _wide_integer in src/analyzer/conversions.py computes integer
    # subexpressions exactly before converting them to a floating type.
    # Stop folding if a step would overflow int64 or divide by zero.
    # `width` is the type that a shift runs in. Without it, only arithmetic.
    fn wide_integer_result(self, node: Node, width: string = '') -> Option[int64]:
        if width != '' and bit_literal(node):
            return match literal_integer(node, width):
                Ok(number) => number
                Err(_) => None
        if node.kind == 'Parenthesized':
            return self.wide_integer_result(node.children.get(0))
        let signed = signed_integer_literal(node)
        if signed is int64:
            return signed
        if node.kind == 'UnaryExpression' and node.token.kind in ['-', '+', '~']:
            let inner = self.wide_integer_result(node.children.get(0))
            if node.token.kind == '+':
                return inner
            if node.token.kind == '~':
                return inner is int64 ? ~inner : None
            return inner is int64 and inner != int64.lowest() ? -inner : None
        if node.kind != 'BinaryExpression':
            return None
        let left = self.wide_integer_result(node.children.get(0))
        let right = self.wide_integer_result(node.children.get(1))
        return self.wide_integer_operation(node.token.kind, left, right)

    fn wide_integer_operation(self, op: string, left: Option[int64], right: Option[int64]) -> Option[int64]:
        if left is not int64 or right is not int64 or op not in ['+', '-', '*', '//', '%', '**']:
            return None
        if op == '**' and (right < 0 or right >= 64):
            return None
        if op == '%' and right == -1:
            return 0
        return match constant_binary(op, ConstantValue('int64', left), ConstantValue('int64', right)):
            Ok(number) => number.number
            Err(_) => None

    fn exact_real_expression(self, node: Node, target: string) -> bool:
        let left = self.wide_integer_result(node.children.get(0))
        let right = self.wide_integer_result(node.children.get(1))
        if left is not int64 or right is not int64 or fits_int32(left) and fits_int32(right):
            return false
        let result = self.wide_integer_operation(node.token.kind, left, right)
        if result is not int64:
            return false
        self.annotate(node, target, '@integer-real', string(result))
        return true
