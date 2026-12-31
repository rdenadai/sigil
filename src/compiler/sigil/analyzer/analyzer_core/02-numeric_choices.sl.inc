    # conversions.sign_arms: a sign before a choice of numeric literals
    # belongs to each selected value. In particular, int8 can represent
    # -128 even though its positive magnitude does not fit.
    fn sign_choice_arms(self, node: Node, written: Option[Token] = None) -> None:
        let choice = node.children.get(0)
        loop choice.kind == 'Parenthesized':
            choice := choice.children.get(0)
        if choice.kind == 'UnaryExpression' and choice.token.kind == '-':
            self.sign_choice_arms(choice)
        if choice.kind not in ['TernaryExpression', 'MatchExpression'] or argument_rank(choice) == 0:
            return
        # Keep the condition, patterns and guards. Each value needs its
        # own token location so that its type and constant do not collide
        # with the annotations of a different arm.
        let at = written ?? node.token
        if choice.kind == 'TernaryExpression':
            for index in 1..3:
                choice.children.set(index, self.signed_choice_arm(choice.children.get(index), at))
        else:
            for index in 1..choice.children.len():
                let arm = choice.children.get(index)
                let last = arm.children.len() - 1
                arm.children.set(last, self.signed_choice_arm(arm.children.get(last), at))
        node.kind := choice.kind
        node.value := choice.value
        node.token := choice.token
        node.children := choice.children

    fn signed_choice_arm(self, value: Node, at: Token) -> Node:
        let operand = value
        loop operand.kind == 'Parenthesized':
            operand := operand.children.get(0)
        if operand.kind == 'UnaryExpression' and operand.token.kind == '-':
            return operand.children.get(0)
        let sign = Token { ...operand.token, kind: '-', value: '-' }
        let arm = Node('UnaryExpression', '-', sign, [operand])
        if operand.kind in ['TernaryExpression', 'MatchExpression']:
            self.sign_choice_arms(arm, at)
        else:
            self.signed_choice_sites.set(constant_site(arm), at)
        return arm

    fn signed_choice_site(self, node: Node, fallback: Token) -> Token:
        if node.kind == 'UnaryExpression' and node.token.kind == '-' and self.signed_choice_sites.len() > 0:
            return self.signed_choice_sites.get(constant_site(node), fallback)
        return fallback

    fn is_numeric_choice(self, node: Node, target: string) -> bool:
        if target not in ['int8', 'int32', 'int64', 'float32', 'float64']:
            return false
        if node.kind == 'Parenthesized':
            return self.is_numeric_choice(node.children.get(0), target)
        if node.kind == 'TernaryExpression':
            return (self.is_number_operand(node.children.get(1), target) and
                    self.is_number_operand(node.children.get(2), target))
        if node.kind == 'MatchExpression' and node.children.len() > 1:
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                if not self.is_number_operand(arm.children.get(arm.children.len() - 1), target):
                    return false
            return true
        return false

    fn is_number_operand(self, node: Node, target: string) -> bool:
        if self.is_numeric_choice(node, target):
            return true
        if self.computed_literal(node):
            return floating_type(target) or self.wide_integer_result(node) is int64
        let leaf = node
        loop leaf.kind == 'Parenthesized' or leaf.kind == 'UnaryExpression' and leaf.token.kind in ['+', '-', '~']:
            leaf := leaf.children.get(0)
        return leaf.kind == 'IntegerLiteral' or leaf.kind == 'FloatLiteral' and floating_type(target)

    fn comparison_literal(self, operand: Node) -> bool:
        let item = operand
        loop item.kind == 'Parenthesized' or item.kind == 'UnaryExpression' and item.token.kind in ['+', '-', '~']:
            item := item.children.get(0)
        return (item.kind in ['IntegerLiteral', 'FloatLiteral'] or self.is_numeric_choice(item, 'float64') or
                self.computed_literal(item))

    # Operators over literals only, such as `-6 + 0`, under any signs.
    fn computed_literal(self, node: Node) -> bool:
        let item = node
        loop item.kind == 'Parenthesized' or item.kind == 'UnaryExpression' and item.token.kind in ['+', '-', '~']:
            item := item.children.get(0)
        return item.kind == 'BinaryExpression' and self.literal_arithmetic(item)

    # The whole expression takes the type, as a single literal does. Only
    # the final value must fit: `130 - 3` is an int8.
    fn place_computed_literal(self, node: Node, source: string, target: string) -> string:
        if floating_type(target):
            if source == 'float32' and target == 'float64':
                return self.widen_float_arithmetic(node) ? target : ''
            let whole = integer_type(source) ? self.wide_integer_result(node) : None
            if whole is int64:
                self.annotate(node, target, '@integer-real', string(whole))
                return target
            return source
        if target not in ['int8', 'int32', 'int64'] or not integer_type(source):
            return source
        let fixed = self.wide_integer_result(node)
        if fixed is not int64:
            return source
        if not fits_integer(target, fixed):
            self.error(node.token, 'E0380', `Value {fixed} out of range for {target}`)
            return ''
        self.annotate(node, target, '@junction-number', string(fixed))
        return target

    # Before two numbers meet: computed literals take the type of the other
    # side. Between two sides of literals, the wider type decides.
    fn place_computed_operands(self, lhs: Node, rhs: Node, left: string, right: string) -> tuple[string, string]:
        let left_computed = self.computed_literal(lhs)
        let right_computed = self.computed_literal(rhs)
        if not (left_computed or right_computed) or not numeric_type(left) or not numeric_type(right):
            return (left, right)
        let left_written = left_computed or self.literal_arithmetic(lhs)
        let right_written = right_computed or self.literal_arithmetic(rhs)
        let widths = ['int32', 'int64', 'float32', 'float64']
        if left_written and right_written:
            if not (widths.contains(left) and widths.contains(right)):
                return (left, right)
            let wider = 'int32'
            for kind in widths:
                if kind == left or kind == right:
                    wider := kind
            return (left == wider ? left : self.adapt_junction_operand(lhs, left, wider),
                    right == wider ? right : self.adapt_junction_operand(rhs, right, wider))
        if right_computed:
            return (left, self.place_computed_literal(rhs, right, left))
        if left_computed:
            return (self.place_computed_literal(lhs, left, right), right)
        return (left, right)

    fn place_number_operand(self, node: Node, source: string, target: string) -> string:
        if node.kind == 'TernaryExpression':
            if (self.place_number_operand(node.children.get(1), source, target) == '' or
                self.place_number_operand(node.children.get(2), source, target) == ''):
                return ''
        else if node.kind == 'MatchExpression':
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                if self.place_number_operand(arm.children.get(arm.children.len() - 1), source, target) == '':
                    return ''
        else if node.kind == 'Parenthesized':
            if self.place_number_operand(node.children.get(0), source, target) == '':
                return ''
        else:
            return self.adapt_junction_operand(node, source, target)
        self.annotate(node, target, '@junction-number')
        return target

    # A union uses int8 only if no alternative accepts the original
    # integer type. An optional destination gives its payload this hint.
    fn narrow_choice_operand(self, expected: string, actual: string, value: Node) -> string:
        if actual not in ['int32', 'int64']:
            return actual
        let target = expected
        loop self.records.base(target) == 'Option':
            target := self.records.arguments(target).get(0)
        if self.records.base(target) == 'Union' and self.records.arguments(target).contains('int8') and not self.records.accepts(target, actual):
            target := 'int8'
        if target == 'int8' and self.is_number_operand(value, target):
            return self.adapt_junction_operand(value, actual, target)
        return actual
