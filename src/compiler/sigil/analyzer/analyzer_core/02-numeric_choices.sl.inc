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
        let leaf = node
        loop leaf.kind == 'Parenthesized' or leaf.kind == 'UnaryExpression' and leaf.token.kind in ['+', '-']:
            leaf := leaf.children.get(0)
        return leaf.kind == 'IntegerLiteral' or leaf.kind == 'FloatLiteral' and floating_type(target)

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

