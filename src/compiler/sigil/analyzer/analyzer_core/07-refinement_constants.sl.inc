    fn refinement_constant_proof(self, layout: RefinementLayout, value: ConstantValue) -> Option[bool]:
        let predicate = layout.node.children.get(1).children.get(0)
        let helpers: map[string, Signature] = {}
        let owner = layout.predicate
        if owner is Signature and owner.module_name == self.module_name and predicate.kind == 'CallExpression':
            let index = self.functions.get(predicate.value, -1)
            if index >= 0:
                let helper = self.signatures.get(index)
                if helper.pure and helper.body.len() == 1 and helper.body.get(0).kind == 'ReturnStatement':
                    let statements = helper.body.get(0).children
                    if statements.len() == 1 and self.refinement_constant_syntax(statements.get(0), {}, layout.builtin_length):
                        helpers.set(predicate.value, helper)
        let evaluator = ConstantEvaluator(helpers, self.comptime_environment(true), self.records, {})
        return self.refinement_constant_condition(predicate, evaluator, {'value': value}, helpers, layout.builtin_length)

    fn refinement_constant_syntax(self, node: Node, helpers: map[string, Signature], builtin_length: bool) -> bool:
        if node.kind in ['IntegerLiteral', 'ByteLiteral', 'StringLiteral', 'CharLiteral', 'BooleanLiteral', 'Identifier']:
            return true
        if node.kind == 'ClassMemberAccess':
            let member = node.children.get(0)
            return member.kind == 'CallExpression' and member.value == 'len' and member.children.len() == 0
        if node.kind == 'CallExpression':
            if not (node.value == 'len' and builtin_length and node.children.len() == 1) and not helpers.contains(node.value):
                return false
        else if node.kind in ['BinaryExpression', 'LogicalExpression']:
            if node.token.kind not in ['==', '!=', '<', '<=', '>', '>=', 'AND', 'OR', '%', '//']:
                return false
        else if node.kind == 'UnaryExpression':
            if node.token.kind not in ['NOT', '+', '-']:
                return false
        else if node.kind != 'Parenthesized':
            return false
        for child in node.children:
            if not self.refinement_constant_syntax(child, helpers, builtin_length):
                return false
        return true

    fn refinement_constant_condition(self, node: Node, evaluator: ConstantEvaluator, values: map[string, ConstantValue],
                                     helpers: map[string, Signature], builtin_length: bool) -> Option[bool]:
        if node.kind == 'Parenthesized':
            return self.refinement_constant_condition(node.children.get(0), evaluator, values, helpers, builtin_length)
        if node.kind == 'UnaryExpression' and node.token.kind == 'NOT':
            let operand = self.refinement_constant_condition(node.children.get(0), evaluator, values, helpers, builtin_length)
            return operand is bool ? not operand : None
        if node.kind == 'LogicalExpression' and node.token.kind in ['AND', 'OR']:
            let left = self.refinement_constant_condition(node.children.get(0), evaluator, values, helpers, builtin_length)
            if left is not bool or left == (node.token.kind == 'OR'):
                return left
            return self.refinement_constant_condition(node.children.get(1), evaluator, values, helpers, builtin_length)
        if node.kind == 'ChainedComparisonExpression':
            let operators = node.children.get(0).children
            let operands = node.children.get(1).children
            for index in 0..operators.len():
                let left = operands.get(index)
                let right = operands.get(index + 1)
                let operator = operators.get(index).token
                let comparison = Node('LogicalExpression', operator.value, operator, [left, right])
                let holds = self.refinement_constant_condition(comparison, evaluator, values, helpers, builtin_length)
                if holds is None or not (holds ?? false):
                    return holds
            return true
        if not self.refinement_constant_syntax(node, helpers, builtin_length):
            return None
        return match evaluator.expression(node, values):
            Ok(result) => result.kind == 'bool' ? result.number != 0 : None
            Err(_) => None

    fn refinement_constant_description(self, given: ConstantValue) -> string:
        let shown = match constant_text(given):
            Ok(value) => value
            Err(_) => 'This value'
        if given.kind not in ['char', 'string']:
            return shown
        let delimiter = shown.contains('\'') and not shown.contains('"') ? '"' : '\''
        let quoted = shown.replace('\\', '\\\\').replace(delimiter, '\\'.join(['', delimiter]))
        let escaped = quoted.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
        return `{delimiter}{escaped}{delimiter}`
