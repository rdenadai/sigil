    fn refinement_constant_proof(self, layout: RefinementLayout, value: ConstantValue, for_default: bool = false) -> Option[bool]:
        let predicate = layout.node.children.get(1).children.get(0)
        # SEP-051 permits literal folding in a cold check. Only a warm
        # check or a build may execute a condition that needs evaluation.
        if (not for_default and self.check_budget.checking and (self.deferred_comptime or self.check_budget.expired()) and
            (value.kind in ['char', 'byte'] or self.requires_condition_evaluation(predicate))):
            return None
        let folded = self.fold_refinement_condition(layout, value, predicate)
        let owner = layout.predicate
        if (folded is bool or for_default or owner is not Signature or
            self.check_budget.checking and (self.deferred_comptime or self.check_budget.expired())):
            return folded
        # Evaluate in the declaring module. A timeout or a failed evaluation
        # leaves the conversion check in the program, as required by SEP-051.
        let evaluator = self.comptime_evaluator()
        let unit = owner.module_name == self.module_name ? self.exports : self.modules.get(owner.module_name)
        let constants = unit is ModuleExports ? unit.proof_collections : {}
        return evaluator.evaluate_condition(predicate, owner.module_name, value, constants)

    # Only closed, immutable collection literals can be evaluated without
    # replaying an initializer or borrowing the caller's local names.
    fn literal_collection(self, node: Node) -> bool:
        if node.kind not in ['ListLiteral', 'TupleLiteral', 'ArrayLiteral', 'SetLiteral']:
            return false
        for child in node.children:
            if child.kind not in ['IntegerLiteral', 'ByteLiteral', 'CharLiteral', 'BooleanLiteral',
                                  'FloatLiteral', 'StringLiteral'] and not self.literal_collection(child):
                return false
        return true

    fn fold_refinement_condition(self, layout: RefinementLayout, value: ConstantValue, predicate: Node) -> Option[bool]:
        if floating_type(value.kind):
            return self.refinement_real_proof(predicate, value)
        let helpers: map[string, Signature] = {}
        let owner = layout.predicate
        if owner is Signature and predicate.kind == 'CallExpression':
            let helper = self.refinement_lexical_helper(owner.module_name, predicate.value)
            if helper is Signature and helper.pure and helper.body.len() == 1 and helper.body.get(0).kind == 'ReturnStatement':
                let statements = helper.body.get(0).children
                if statements.len() == 1 and self.refinement_constant_syntax(statements.get(0), {}, layout.builtin_length):
                    helpers.set(predicate.value, helper)
        let globals = owner is Signature ? self.refinement_lexical_constants(owner.module_name) : {}
        let evaluator = ConstantEvaluator(helpers, globals, self.records, {})
        let locals = {'value': value}
        for name, item in globals:
            if name != 'value':
                locals.set(name, item)
        return self.refinement_constant_condition(predicate, evaluator, locals, helpers, layout.builtin_length)

    fn requires_condition_evaluation(self, node: Node) -> bool:
        if node.kind in ['JunctionLiteral', 'ByteLiteral', 'CharLiteral']:
            return true
        if node.kind == 'CallExpression' and node.value != 'len':
            return true
        for child in node.children:
            if self.requires_condition_evaluation(child):
                return true
        return false

    fn refinement_lexical_helper(self, module_name: string, name: string) -> Option[Signature]:
        if module_name == self.module_name:
            let index = self.functions.get(name, -1)
            return index < 0 ? None : self.signatures.get(index)
        let owner = self.modules.get(module_name)
        return owner is ModuleExports ? owner.proof_functions.get(name) : None

    fn refinement_lexical_constants(self, module_name: string) -> map[string, ConstantValue]:
        if module_name == self.module_name:
            return self.comptime_environment(true)
        let constants: map[string, ConstantValue] = {}
        let owner = self.modules.get(module_name)
        if owner is ModuleExports:
            for binding in owner.proof_bindings:
                let known = binding.integer_value
                if binding.module_name == module_name and not binding.mutable and known is int64 and integer_type(binding.type_name):
                    constants.set(binding.name, ConstantValue(binding.type_name, known))
        return constants

    fn refinement_real_proof(self, node: Node, value: ConstantValue) -> Option[bool]:
        if node.kind == 'LogicalExpression' and (node.token.kind == 'IN' or node.value == 'not in'):
            let choices = node.children.get(1)
            if choices.kind not in ['ListLiteral', 'TupleLiteral', 'SetLiteral']:
                return None
            let operator = Token { ...node.token, kind: '==', value: '==' }
            for item in choices.children:
                let comparison = Node('LogicalExpression', '==', operator, [node.children.get(0), item])
                let equal = self.refinement_real_proof(comparison, value)
                if equal is None:
                    return None
                if equal ?? false:
                    return node.value != 'not in'
            return node.value == 'not in'
        if node.kind == 'ChainedComparisonExpression':
            let operators = node.children.get(0).children
            let operands = node.children.get(1).children
            for index in 0..operators.len():
                let operator = operators.get(index).token
                let comparison = Node('LogicalExpression', operator.value, operator, [operands.get(index), operands.get(index + 1)])
                let holds = self.refinement_real_proof(comparison, value)
                if holds is None or not (holds ?? false):
                    return holds
            return true
        if not self.refinement_exact_real_syntax(node):
            return None
        let evaluator = ConstantEvaluator({}, {}, self.records, {})
        return match evaluator.expression(node, {'value': value}):
            Ok(result) => result.kind == 'bool' ? result.number != 0 : None
            Err(_) => None

    fn refinement_exact_real_syntax(self, node: Node) -> bool:
        if node.kind == 'Identifier':
            return node.value == 'value'
        if node.kind == 'BooleanLiteral':
            return true
        if node.kind == 'IntegerLiteral':
            let number = signed_integer_literal(node)
            return number is int64 and number >= -16777216 and number <= 16777216
        if node.kind == 'FloatLiteral':
            return match float64.parse(node.value.replace('_', '')):
                Ok(real) => real == float64(float32(real))
                Err(_) => false
        if node.kind == 'UnaryExpression' and node.token.kind not in ['NOT', '+', '-']:
            return false
        if node.kind == 'LogicalExpression' and node.token.kind not in ['AND', 'OR', '==', '!=', '<', '<=', '>', '>=']:
            return false
        if node.kind not in ['UnaryExpression', 'LogicalExpression', 'Parenthesized']:
            return false
        for child in node.children:
            if not self.refinement_exact_real_syntax(child):
                return false
        return true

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
        else if node.kind not in ['Parenthesized', 'JunctionLiteral']:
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
        if node.kind == 'LogicalExpression' and (node.token.kind == 'IN' or node.value == 'not in'):
            let item = self.refinement_constant_operand(node.children.get(0), evaluator, values, helpers, builtin_length)
            if item is not ConstantValue:
                return None
            let present = self.refinement_constant_contains(item, node.children.get(1), evaluator, values, helpers, builtin_length)
            return present is bool ? present != (node.value == 'not in') : None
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
        let value = self.refinement_constant_operand(node, evaluator, values, helpers, builtin_length)
        if value is ConstantValue and (value.kind == 'bool' or self.records.junction(value.kind)):
            return value.number != 0
        return None

    fn refinement_constant_operand(self, node: Node, evaluator: ConstantEvaluator, values: map[string, ConstantValue],
                                    helpers: map[string, Signature], builtin_length: bool) -> Option[ConstantValue]:
        if not self.refinement_constant_syntax(node, helpers, builtin_length):
            return None
        return match evaluator.expression(node, values):
            Ok(result) => result
            Err(_) => None

    fn refinement_constant_contains(self, item: ConstantValue, container: Node, evaluator: ConstantEvaluator,
                                     values: map[string, ConstantValue], helpers: map[string, Signature],
                                     builtin_length: bool) -> Option[bool]:
        if container.kind in ['ListLiteral', 'SetLiteral', 'TupleLiteral']:
            let found = false
            for child in container.children:
                let value = self.refinement_constant_operand(child, evaluator, values, helpers, builtin_length)
                if value is not ConstantValue:
                    return None
                let equal = match constant_binary('==', item, value):
                    Ok(result) => result.number != 0
                    Err(_) => None
                if equal is not bool:
                    return None
                found := found or equal
            return found
        if container.kind == 'RangeExpression' and integer_type(item.kind):
            let start = self.refinement_constant_operand(container.children.get(0), evaluator, values, helpers, builtin_length)
            let stop = self.refinement_constant_operand(container.children.get(1), evaluator, values, helpers, builtin_length)
            if start is not ConstantValue or stop is not ConstantValue or not integer_type(start.kind) or not integer_type(stop.kind):
                return None
            if item.number == stop.number:
                return container.value == '..='
            return (start.number <= item.number and item.number < stop.number or stop.number < item.number and item.number <= start.number)
        let text = self.refinement_constant_operand(container, evaluator, values, helpers, builtin_length)
        if text is not ConstantValue or text.kind != 'string' or item.kind not in ['char', 'string']:
            return None
        return match constant_text(item):
            Ok(needle) => text.text.contains(needle)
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
