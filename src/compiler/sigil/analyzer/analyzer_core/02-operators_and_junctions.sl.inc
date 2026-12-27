    fn option_storage_type(self, node: Node) -> string:
        if node.kind == 'Identifier':
            let index = self.lookup(node.value)
            if index >= 0:
                let original = self.bindings.get(index).type_name
                let narrowed = self.narrowed.get(index, '')
                if self.records.base(original) == 'Option' and self.records.arguments(original).get(0) == narrowed:
                    self.annotate(node, original, binding_index=index)
                    return original
        return self.expression_type(node)

    fn literal_arithmetic(self, node: Node) -> bool:
        if node.kind in ['FloatLiteral', 'IntegerLiteral']:
            return true
        if node.kind == 'Parenthesized' or node.kind == 'UnaryExpression' and node.token.kind in ['+', '-']:
            return self.literal_arithmetic(node.children.get(0))
        return (node.kind == 'BinaryExpression' and node.token.kind in ['+', '-', '*', '/', '//', '%', '**'] and
                self.literal_arithmetic(node.children.get(0)) and self.literal_arithmetic(node.children.get(1)))

    fn binary_type(self, node: Node, expected: string = '') -> string:
        let operator = node.token.kind
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        if operator == 'IN' or node.value == 'not in':
            return self.membership_type(node, lhs, rhs)
        if operator == 'IS':
            let target = self.named_type_test(rhs)
            if target is Node:
                return self.type_test(node, target)
        let compare = operator in ['==', '!=']
        let right_index = compare and rhs.kind == 'Identifier' ? self.lookup(rhs.value) : -1
        let widen = expected in ['@wide-float', 'float64'] and self.literal_arithmetic(node)
        let matrix_receiver = rhs.kind == 'Identifier' ? self.lookup(rhs.value) : -1
        let wide_choice = (not compare and matrix_receiver >= 0 and self.bindings.get(matrix_receiver).type_name == 'float64' and
                           self.is_numeric_choice(lhs, 'float64'))
        let matrix_hint = lhs.kind == 'MatrixLiteral' ? (matrix_receiver >= 0 and self.records.base(self.bindings.get(matrix_receiver).type_name) == 'Matrix' ?
                          self.bindings.get(matrix_receiver).type_name : expected) : ''
        let hint = matrix_hint != '' ? matrix_hint : widen or wide_choice ? '@wide-float' : right_index >= 0 ? self.optional_comparison_hint(self.bindings.get(right_index).type_name, lhs) : ''
        let presence_test = operator in ['==', '!=', 'IS'] and (lhs.kind == 'NoneLiteral' or rhs.kind == 'NoneLiteral')
        let defer_left = compare and self.needs_collection_context(lhs, direct=true) and not self.needs_collection_context(rhs, direct=true)
        let left = defer_left ? '' : presence_test ? self.option_storage_type(lhs) : self.expression_type(lhs, hint)
        let left_open = self.open_result_issue(lhs, left)
        if left_open is AnalysisIssue:
            self.errors.append(left_open)
            return ''
        let short_circuit = operator in ['AND', 'OR']
        let previous = short_circuit ? self.copy_narrowing(self.narrowed) : {}
        if short_circuit:
            self.apply_condition_facts(lhs, operator == 'AND')
        let right_matrix = rhs.kind == 'MatrixLiteral' and self.records.base(left) == 'Matrix'
        let right_collection = compare and self.needs_collection_context(rhs, direct=true) ? self.collection_context(left) : ''
        let right_hint = (right_matrix ? left : widen ? '@wide-float' : right_collection != '' ? right_collection :
                          compare ? self.optional_comparison_hint(left, rhs) :
                          left == 'float64' and (self.literal_arithmetic(rhs) or self.is_numeric_choice(rhs, left)) ? '@wide-float' : '')
        let right = presence_test ? self.option_storage_type(rhs) : self.expression_type(rhs, right_hint)
        if defer_left and right != '':
            left := self.expression_type(lhs, self.collection_context(right))
        if short_circuit:
            self.narrowed := self.common_narrowing([previous, self.narrowed])
        let right_open = self.open_result_issue(rhs, right)
        if right_open is AnalysisIssue:
            self.errors.append(right_open)
            return ''
        if left == '' or right == '':
            return ''
        let presence = ((left == 'none' and self.records.base(right) != 'Union') or
                        (right == 'none' and self.records.base(left) != 'Union'))
        if compare and not presence and (not self.supports_comparing_tasks(left, node.token) or not self.supports_comparing_tasks(right, node.token)):
            return ''
        if operator != 'IS' and (self.records.base(left) == 'Matrix' or self.records.base(right) == 'Matrix'):
            return self.matrix_binary(node, left, right)
        if self.records.junction(left) or self.records.junction(right):
            let adapted_right = self.adapt_junction_operand(rhs, right, self.homogeneous_number(left, 0))
            if adapted_right == '':
                return ''
            let adapted_left = adapted_right == right ? self.adapt_junction_operand(lhs, left, self.homogeneous_number(right, 0)) : left
            if adapted_left == '':
                return ''
            return self.junction_binary(node, adapted_left, adapted_right, 0)
        let kind = self.scalar_binary(node, left, right)
        # An all-literal true division rounds in the enclosing floating context.
        return widen and operator == '/' and kind == 'float32' ? 'float64' : kind

    fn place_matrix_value(self, node: Node, source: string, element: string) -> string:
        if source == '':
            return ''
        let number = signed_integer_literal(node)
        if number is not None and floating_type(element) and not matrix_integer_exact(number ?? 0, element):
            self.error(node.token, 'E0380', `{element} cannot hold {number ?? 0} exactly`,
                       help='Choose a wider element type, or write the rounded value as a float')
            return ''
        if element != 'bool' and (number is not None or node.kind == 'FloatLiteral' and floating_type(element)):
            let adjusted = self.adapt_junction_operand(node, source, element)
            if adjusted != source:
                return adjusted
        let reason = matrix_conversion(source, element)
        if reason != '':
            self.error(node.token, 'E0300', `Cannot use {self.records.shown(source)} as an element of Matrix[{element}]`, help=reason)
            return ''
        return element

    fn matrix_literal(self, node: Node, expected: string) -> string:
        let hint = matrix_context(expected, self.records)
        let element = hint == '' ? 'float64' : hint
        if not matrix_element(element):
            self.skip(node.token)
            return ''
        for index in 0..(node.children.len() - 1):
            let value = node.children.get(index)
            let actual = self.expression_type(value, element)
            if self.place_matrix_value(value, actual, element) == '':
                return ''
        return self.records.apply_type('Matrix', [element])

    fn matrix_binary(self, node: Node, left_kind: string, right_kind: string) -> string:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let left_matrix = self.records.base(left_kind) == 'Matrix'
        let right_matrix = self.records.base(right_kind) == 'Matrix'
        let operator = node.token.kind
        if operator in ['==', '!=']:
            if left_kind == right_kind:
                return 'bool'
            self.error(node.token, 'E0300', `Cannot compare {left_kind} with {right_kind}`)
            return ''
        let explanation = match operator:
            '<' => '`less` of `std.numbers.matrix` compares the elements and returns a mask'
            '<=' => '`less_equal` of `std.numbers.matrix` compares the elements and returns a mask'
            '>' => '`greater` of `std.numbers.matrix` compares the elements and returns a mask'
            '>=' => '`greater_equal` of `std.numbers.matrix` compares the elements and returns a mask'
            '+' or '-' or '*' or '/' => ''
            _ => 'The operators of a matrix are `+`, `-`, `*`, `/`, `==` and `!=`'
        let message = `Cannot perform operation '{operator}' between {left_kind} and {right_kind}`
        if explanation != '':
            self.error(node.token, 'E0300', message, help=explanation)
            return ''
        let left = left_matrix ? self.records.arguments(left_kind).get(0) : left_kind
        let right = right_matrix ? self.records.arguments(right_kind).get(0) : right_kind
        if left.starts_with('$') or right.starts_with('$'):
            self.skip(node.token)
            return ''
        if not left_matrix and matrix_element(right) and right != 'bool' and argument_rank(lhs) > 0:
            left := self.place_matrix_value(lhs, left, right)
        if not right_matrix and matrix_element(left) and left != 'bool' and argument_rank(rhs) > 0:
            right := self.place_matrix_value(rhs, right, left)
        if left == '' or right == '':
            return ''
        if not matrix_element(left) or not matrix_element(right) or left == 'bool' or right == 'bool':
            self.error(node.token, 'E0300', message,
                       help='Arithmetic needs numbers: a matrix of them on one side, and a matrix or a number on the other')
            return ''
        if left != right:
            self.error(node.token, 'E0300', message, help='Both operands need the same element type; convert one of them explicitly')
            return ''
        let first = literal_matrix_shape(lhs)
        let second = literal_matrix_shape(rhs)
        if first is list[int64] and second is list[int64] and not broadcast_shapes(first, second):
            self.error(node.token, 'E0398', `The shapes {first} and {second} do not fit together`,
                       help='Lined up at the last dimension, two lengths must be equal, or one of them must be 1')
            return ''
        let element = operator == '/' and not floating_type(left) ? 'float64' : left
        return self.records.apply_type('Matrix', [element])

    fn scalar_binary(self, node: Node, left_kind: string, right_kind: string, distributed: bool = false) -> string:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let operator = node.token.kind
        if operator == 'IS':
            return self.identity_type(node, left_kind, right_kind, distributed)
        let left = self.records.base(right_kind) in ['Option', 'Union'] ? left_kind : refinement_storage(left_kind)
        let right = self.records.base(left_kind) in ['Option', 'Union'] ? right_kind : refinement_storage(right_kind)
        if operator == 'AND' or operator == 'OR':
            if left != 'bool' or right != 'bool':
                let name = operator == 'AND' ? 'and' : 'or'
                self.error(node.token, 'E0300', `Logical operator '{name}' requires bool operands`)
                return ''
            return 'bool'
        let with_complex = (left == 'complex' or right == 'complex') and numeric_type(left) and numeric_type(right)
        if not distributed and numeric_type(left) and numeric_type(right) and left != right and not with_complex:
            let left_float = floating_type(left) and argument_rank(lhs) == 1
            let right_float = floating_type(right) and argument_rank(rhs) == 1
            let left_integer = signed_integer_literal(lhs) is not None
            let right_integer = signed_integer_literal(rhs) is not None
            let left_literal = left_integer or left_float
            let right_literal = right_integer or right_float
            if self.is_numeric_choice(rhs, left):
                right := self.adapt_junction_operand(rhs, right, left)
            else if self.is_numeric_choice(lhs, right):
                left := self.adapt_junction_operand(lhs, left, right)
            else if left_integer and right_integer:
                if not self.fits_narrow_literal(left, rhs):
                    return ''
                right := left
            else if left_literal and right_literal:
                if left == 'float32':
                    right := left
                else:
                    left := right
            else if left_integer and right != 'byte':
                if not self.fits_narrow_literal(right, lhs):
                    return ''
                left := right
            else if right_integer and left != 'byte':
                if not self.fits_narrow_literal(left, rhs):
                    return ''
                right := left
            else if left_float and right == 'float64':
                left := self.adapt_junction_operand(lhs, left, right)
            else if right_float and left == 'float64':
                right := self.adapt_junction_operand(rhs, right, left)
        if left == '' or right == '':
            return ''
        if operator == '==' or operator == '!=' or operator == '<' or operator == '>' or operator == '<=' or operator == '>=':
            let equality = operator == '==' or operator == '!='
            if not equality and left == right and self.classes.get(self.records.base(left)) is None:
                return self.ordered_comparison(node.token, left)
            if ((left != right or self.classes.get(self.records.base(left)) is ClassLayout) and
                (self.records.contains_class(left) or self.records.contains_class(right))):
                return self.compare_classes(node, left, right, equality)
            if equality and (not self.require_equality(left, node.token) or left != right and not self.require_equality(right, node.token)):
                return ''
            let widened_float = not distributed and equality and floating_type(left) and floating_type(right)
            let option_equality = equality and (self.can_store(left, right, rhs) and self.records.base(left) == 'Option' or
                                                  self.can_store(right, left, lhs) and self.records.base(right) == 'Option' or
                                                  self.records.base(left) == 'Option' and self.records.arguments(left).get(0) == 'int8' and self.can_store('int8', right, rhs) or
                                                  self.records.base(right) == 'Option' and self.records.arguments(right).get(0) == 'int8' and self.can_store('int8', left, lhs))
            let union_equality = equality and ((self.records.base(left) == 'Union' and self.records.accepts(left, right)) or
                                                (self.records.base(right) == 'Union' and self.records.accepts(right, left)))
            if union_equality:
                return 'bool'
            let ordered = self.records.orderable(left, self.active_generics)
            if (left != right and not widened_float and not option_equality and not (equality and with_complex)) or (not equality and not ordered):
                self.error(node.token, 'E0300', `Cannot compare {left} with {right}`)
                return ''
            return 'bool'
        if self.records.contains_class(left) or self.records.contains_class(right):
            let method = match operator:
                '+' => 'add'
                '-' => 'subtract'
                '*' => 'multiply'
                '/' => 'divide'
                _ => ''
            let owner = self.records.root_method(left, method)
            if owner is ClassLayout and self.records.has_core_method(left, method, allow_user_effects=true):
                let declared = owner.methods.get(method)
                if declared is ClassMethod:
                    let signature = self.member_signature(left, owner, declared)
                    if self.records.accepts(signature.parameter_types.get(0), right):
                        if not self.require_call_effects(signature.effects, node.token):
                            return ''
                        self.track_blocking_call(node, declared.signature)
                        self.annotate(node, signature.return_type, '@class-arithmetic', method)
                        return signature.return_type
            self.skip(node.token)
            return ''
        if self.records.base(left) == 'Union' or self.records.base(right) == 'Union':
            if operator in ['+', '-', '*', '/', '//', '%', '**']:
                self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {self.records.shown(left)} and {self.records.shown(right)}`)
            else:
                self.skip(node.token)
            return ''
        let bitwise = operator in ['&', '|', '^', '<<', '>>']
        if not bitwise and not (operator in ['+', '-', '*', '/', '//', '%', '**']):
            self.skip(node.token)
            return ''
        if with_complex and operator in ['+', '-', '*', '/']:
            return 'complex'
        if with_complex and operator == '**':
            self.error(node.token, 'E0300', `Cannot perform operation '**' with complex operands`)
            return ''
        if (left == 'byte' or right == 'byte') and integer_type(left) and integer_type(right):
            if operator == '/':
                return left == 'int64' or right == 'int64' ? 'float64' : 'float32'
            return left == 'int64' or right == 'int64' ? 'int64' : 'int32'
        if left == right and left.slice(0, 1) == '$':
            let bound = match operator:
                '+' => 'Addable'
                '-' => 'Subtractable'
                '*' => 'Multipliable'
                '/' => 'Divisible'
                _ => ''
            if bound != '' and self.records.covers(left, bound, self.active_generics):
                return left
        if left != right or not numeric_type(left):
            self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {left} and {right}`)
            return ''
        if bitwise and not integer_type(left):
            self.error(node.token, 'E0300', `Operator '{operator}' requires integer operands`)
            return ''
        if left == 'complex' and (operator == '//' or operator == '%'):
            self.error(node.token, 'E0300', `Operator '{operator}' does not support complex operands`)
            return ''
        if operator == '/' or operator == '//' or operator == '%':
            let sign_literal = rhs.kind == 'UnaryExpression' and rhs.token.kind == '-' and rhs.children.get(0).kind == 'IntegerLiteral'
            let divisor = rhs.kind == 'IntegerLiteral' or sign_literal ? self.integer_constant(rhs) : None
            if divisor is not None and (divisor ?? 1) == 0:
                self.error(node.token, 'E0380', 'Division by zero')
                return ''
            if rhs.kind == 'FloatLiteral':
                let spelling = rhs.value.replace('_', '')
                let zero = match float64.parse(spelling):
                    Ok(number) => number == 0.0
                    Err(_) => false
                if zero:
                    self.error(node.token, 'E0380', 'Division by zero')
                    return ''
            if operator == '/' and integer_type(left):
                return left == 'int64' ? 'float64' : 'float32'
        return left

    fn identity_type(self, node: Node, left_kind: string, right_kind: string, distributed: bool) -> string:
        let left = left_kind
        let right = right_kind
        if left == 'none' or right == 'none':
            let held = left == 'none' ? right : left
            if self.records.base(held) == 'Union':
                return self.reject_union_absence(node.token, held)
            return 'bool'
        if left != right and not distributed and numeric_type(left) and numeric_type(right):
            right := self.identity_literal(node.children.get(1), right, left)
            if right == '':
                return ''
            if left != right:
                left := self.identity_literal(node.children.get(0), left, right)
                if left == '':
                    return ''
        let lhs = self.records.base(left)
        let rhs = self.records.base(right)
        let class_pair = self.classes.get(lhs) is ClassLayout and self.classes.get(rhs) is ClassLayout
        if left == right and (numeric_type(left) or left in ['bool', 'char', 'string'] or class_pair or
                              lhs in ['array', 'list', 'set', 'map', 'Matrix', 'range', 'Iterator']):
            return 'bool'
        if class_pair and left == lhs and right == rhs and (self.records.accepts(left, right) or self.records.accepts(right, left)):
            return 'bool'
        self.error(node.token, 'E0300', `Cannot compare identity of {self.records.shown(left)} with {self.records.shown(right)}`)
        return ''

    fn identity_literal(self, node: Node, actual: string, target: string) -> string:
        if target == 'complex':
            return actual
        if target == 'byte':
            let exact = signed_integer_literal(node)
            if exact is int64 and (exact < 0 or exact > 255):
                self.error(node.token, 'E0380', `Value {exact} out of range for byte`)
                return ''
        return self.adapt_junction_operand(node, actual, target)

    fn reject_union_absence(self, token: Token, kind: string) -> string:
        let note = 'A union cannot hold None'
        let help = 'Remove the test; use Option[...] for a value that may be absent'
        for member in self.records.arguments(kind):
            if self.records.base(member) == 'Option':
                note := 'A union cannot hold None; absence lives in its Option members'
                help := ''.join(['Match the Option member, `o: ', self.records.shown(member), ' => ...`, and test `o is None` inside it'])
                break
        self.error(token, 'E0322', `None is not a member of {self.records.shown(kind)}`, note=note, help=help)
        return ''

    fn core_class_method(self, kind: string, name: string) -> Option[ClassMethod]:
        let owner = self.records.root_method(kind, name)
        return owner is ClassLayout ? owner.methods.get(name) : None

    fn require_nonblocking_method(self, kind: string, name: string, token: Token, code: string, message: string) -> None:
        let method = self.core_class_method(kind, name)
        if method is ClassMethod:
            self.checked_methods.append(CheckedMethodUse(method.signature, token, code, message))

    fn compare_classes(self, node: Node, left: string, right: string, equality: bool) -> string:
        let receiver = self.classes.get(self.records.base(left))
        let other = self.classes.get(self.records.base(right))
        if receiver is not ClassLayout or other is not ClassLayout:
            self.skip(node.token)
            return ''
        if equality:
            for layout in (receiver.name == other.name ? [receiver] : [receiver, other]):
                if self.records.root_method(layout.self_kind, 'equals') is not None and not self.records.has_core_method(layout.self_kind, 'equals'):
                    let display = self.records.shown(layout.self_kind)
                    self.error(node.token, 'E0300', `Cannot compare values of type {display}`,
                        note=`'{layout.node.value}.equals' does not have the signature that the built-in operation calls`,
                        help='Declare it as `fn equals(self, other: Self) -> bool`, or give the method another name')
                    return ''
                let display = self.records.shown(layout.self_kind)
                self.require_nonblocking_method(layout.self_kind, 'equals', node.token, 'E0300', `Cannot compare values of type {display}`)
            if left == right:
                return 'bool'
        else if left == right:
            if not left.contains('$') or not self.records.has_core_method(left, 'compare'):
                return self.ordered_comparison(node.token, left)
            let shown = self.records.shown(left, source_types=true)
            self.check_order_effects(left, node.token, 'E0300', `Cannot compare {shown} with {shown}`)
            return 'bool'
        self.error(node.token, 'E0300', `Cannot compare {left} with {right}`)
        return ''

    fn homogeneous_number(self, kind: string, depth: int64) -> string:
        if depth >= 32:
            return ''
        if not self.records.junction(kind):
            return kind in ['int8', 'int32', 'int64', 'float32', 'float64', 'complex'] ? kind : ''
        let parts = self.records.arguments(kind)
        if parts.len() == 0:
            return ''
        let expected = self.homogeneous_number(parts.get(0), depth + 1)
        if expected == '':
            return ''
        for index in 1..parts.len():
            if self.homogeneous_number(parts.get(index), depth + 1) != expected:
                return ''
        return expected

    fn adapt_junction_operand(self, node: Node, actual: string, target: string) -> string:
        if target == '' or actual == target:
            return actual
        if self.records.junction(actual):
            if node.kind != 'JunctionLiteral':
                return actual
            let roles = self.records.arguments(actual)
            if roles.len() != node.children.len():
                return actual
            let placed: list[string] = []
            let changed = false
            for index in 0..roles.len():
                let result = self.adapt_junction_operand(node.children.get(index), roles.get(index), target)
                if result == '':
                    return ''
                placed.append(result)
                changed := changed or result != roles.get(index)
            if not changed:
                return actual
            let kind = self.records.apply_type(self.records.base(actual), placed)
            self.annotate(node, kind, '@junction-retag', self.records.apply_type('tuple', placed))
            return kind
        if self.is_numeric_choice(node, target):
            return self.place_number_operand(node, actual, target)
        let chain: list[Node] = []
        let literal_node = node
        loop literal_node.kind == 'Parenthesized' or literal_node.kind == 'UnaryExpression' and literal_node.token.kind in ['-', '+']:
            chain.append(literal_node)
            literal_node := literal_node.children.get(0)
        let integer = literal_node.kind == 'IntegerLiteral'
        if target == 'complex' and (integer or actual != 'float32'):
            return actual
        let destination = target == 'complex' ? 'float64' : target
        if not integer and (literal_node.kind != 'FloatLiteral' or not floating_type(destination)):
            return actual
        if integer and not self.fits_narrow_literal(destination, node):
            return ''
        let fixed = integer ? signed_integer_literal(node) : None
        if integer and fixed is None and chain.len() > 0:
            self.skip(node.token)
            return ''
        chain.append(literal_node)
        for part in chain:
            let folded = ''
            if fixed is not None and not floating_type(destination) and part.token.line == node.token.line and part.token.column == node.token.column:
                folded := string(fixed ?? 0)
            self.annotate(part, destination, '@junction-number', folded)
        return destination

    fn junction_binary(self, node: Node, left: string, right: string, depth: int64) -> string:
        let left_junction = self.records.junction(left)
        let right_junction = self.records.junction(right)
        if not left_junction and not right_junction:
            return self.scalar_binary(node, left, right, distributed=true)
        let left_members = left_junction ? self.records.arguments(left) : [left]
        let right_members = right_junction ? self.records.arguments(right) : [right]
        if depth >= 32 or left_members.len() * right_members.len() > 1024:
            self.skip(node.token)
            return ''
        let mode = self.records.base(left_junction ? left : right)
        let results: list[string] = []
        for a in left_members:
            for b in right_members:
                let result = self.junction_binary(node, a, b, depth + 1)
                if result == '':
                    return ''
                results.append(result)
        return self.records.apply_type(mode, results)

    fn comparison_literal(self, operand: Node) -> bool:
        let item = operand
        loop item.kind == 'Parenthesized' or item.kind == 'UnaryExpression' and item.token.kind in ['+', '-']:
            item := item.children.get(0)
        return item.kind in ['IntegerLiteral', 'FloatLiteral']

    fn chained_comparison(self, node: Node) -> string:
        let operators = node.children.get(0).children
        let operands = node.children.get(1).children
        for operand in operands:
            let pending = [operand]
            loop pending.len() > 0:
                let item = pending.pop()
                if item is Node:
                    if item.kind == 'AssignmentExpression' or item.token.kind in ['++', '--']:
                        self.skip(item.token)
                        return ''
                    for child in item.children:
                        pending.append(child)
        let kinds: list[string] = []
        let literals: list[bool] = []
        let governing = ''
        for operand in operands:
            let kind = self.expression_type(operand)
            if kind == '':
                return ''
            kinds.append(kind)
            let numeric_literal = self.comparison_literal(operand)
            literals.append(numeric_literal)
            if not numeric_literal and governing == '':
                governing := kind
        if governing == '' and kinds.contains('float32'):
            governing := 'float32'
        # An operand is evaluated once, so a literal uses the same width on both sides.
        if governing in ['int8', 'int32', 'int64', 'float32', 'float64']:
            for index in 0..operands.len():
                if literals.get(index):
                    let placed = self.adapt_junction_operand(operands.get(index), kinds.get(index), governing)
                    if placed == '':
                        return ''
                    kinds.set(index, placed)
        for index in 0..operators.len():
            let left = kinds.get(index)
            let right = kinds.get(index + 1)
            let operator = operators.get(index)
            if self.records.junction(left) or self.records.junction(right):
                self.skip(operator.token)
                return ''
            if left != right and governing != '':
                self.error(operator.token, 'E0300', `Cannot compare {self.records.shown(left)} with {self.records.shown(right)}`)
                return ''
            if index == 0 and self.ordered_comparison(operator.token, left) == '':
                return ''
        return 'bool'

    fn range_type(self, node: Node) -> string:
        let lower = self.expression_type(node.children.get(0))
        let upper = self.expression_type(node.children.get(1))
        if lower == '' or upper == '':
            return ''
        if not integer_type(lower) or not integer_type(upper):
            self.error(node.token, 'E0300', 'Range bounds must be integer types')
            return ''
        let element = lower == upper ? lower : lower == 'int64' or upper == 'int64' ? 'int64' : 'int32'
        return self.records.apply_type('range', [element])

    fn junction_literal(self, node: Node, expected: string) -> string:
        let mode = node.value.lower()
        let scalar_place = expected.starts_with('@call:') ? expected.slice(6, expected.len()) : ''
        let contextual = self.records.junction(expected) and not expected.contains('$')
        let allowed = contextual ? self.records.arguments(expected) : []
        if contextual and self.records.base(expected) != mode:
            self.error(node.token, 'E0373', `Cannot initialize {self.records.base(expected)} junction with {mode} constructor`)
            return ''
        if not contextual and node.children.len() == 0:
            self.error(node.token, 'E0373', `Empty {mode} junction requires an expected type`)
            return ''
        let placed: list[string] = []
        for child in node.children:
            let hint = allowed.len() == 1 ? allowed.get(0) : ''
            if hint == '' and child.kind == 'JunctionLiteral':
                let matching: list[string] = []
                for place in allowed:
                    if self.records.base(place) == child.value.lower():
                        matching.append(place)
                if matching.len() == 1:
                    hint := matching.get(0)
            if child.kind == 'JunctionLiteral' and scalar_place != '':
                hint := expected
            let literal_float = (hint == 'float64' or scalar_place == 'float64') and argument_rank(child) == 1
            let actual = self.expression_type(child, literal_float ? '@wide-float' : hint)
            if actual == '':
                return ''
            if self.records.holds_task(actual):
                self.error(child.token, 'E0382', `A junction cannot hold '{self.records.shown(actual)}', because nothing can await a Task inside it`)
                return ''
            if self.records.base(actual) == 'Union':
                for allowed_kind in allowed:
                    if self.records.base(allowed_kind) != 'Union' and self.records.accepts(allowed_kind, actual):
                        self.skip(child.token)
                        return ''
                self.error(child.token, 'E0382', `{self.records.shown(actual)} is not supported as a junction member`)
                return ''
            let chosen = actual
            if numeric_type(scalar_place) and signed_integer_literal(child) is not None:
                if not self.fits_narrow_literal(scalar_place, child):
                    return ''
                if scalar_place != 'byte':
                    chosen := scalar_place
            if contextual and not allowed.contains(actual):
                chosen := ''
                for target in allowed:
                    let protocol_target = self.records.protocol_layout(target)
                    if protocol_target is RecordLayout:
                        if self.records.value_conformance(actual, target, self.active_generics) == '':
                            self.place_protocol(child, actual, target, protocol_target, child.token)
                            chosen := target
                            break
                        continue
                    let signed = signed_integer_literal(child) is not None
                    if target in ['int8', 'int32'] and signed and not self.fits_narrow_literal(target, child):
                        return ''
                    let literal_number = signed and floating_type(target) and integer_type(actual)
                    if not literal_number and (not self.can_store(target, actual, child) or
                            not (self.records.junction_retype(actual, target) or target == 'int8' and signed)):
                        continue
                    if (self.records.contains_class(actual) or self.records.contains_class(target) or
                            (floating_type(target) and floating_type(actual) and argument_rank(child) == 1)):
                        self.skip(child.token)
                        return ''
                    chosen := target
                    break
                if chosen == '':
                    self.error(child.token, 'E0382', `Junction member type {actual} is not allowed by {expected}`)
                    return ''
            placed.append(chosen)
        let result = contextual ? expected : self.records.apply_type(mode, placed)
        self.annotate(node, result, '@junction-tags', self.records.apply_type('tuple', placed))
        return result

    fn collection_placement(self, target: string, actual: string, value: Node) -> string:
        if (target.contains('.refined.') or actual.contains('.refined.')) and self.records.accepts(target, actual):
            return target
        if target == JSON_TYPE or target.starts_with('Union[') or target.starts_with('Option[Union['):
            if self.can_store(target, actual, value):
                return target
            self.error(value.token, 'E0300', `Cannot assign {self.records.shown(actual)} to {self.records.shown(target)}`)
            return ''
        return self.fit_generic_argument(target, actual, value)

    fn collection_literal_member(self, node: Node, kind: string) -> bool:
        let family = self.records.base(kind)
        return match node.kind:
            'ArrayLiteral' => family == 'array'
            'ListLiteral' => family == 'list'
            'MapLiteral' => family == 'map'
            'SetLiteral' => family == 'set' or (node.children.len() == 0 and family == 'map')
            'TupleLiteral' => family == 'tuple...' or (family in ['tuple', 'Entry'] and self.records.arguments(kind).len() == node.children.len())
            _ => false

    fn collection_literal_hint(self, node: Node, expected: string) -> string:
        let payload = expected
        loop self.records.base(payload) == 'Option':
            payload := self.records.arguments(payload).get(0)
        if self.records.base(payload) != 'Union':
            return payload
        let hint = ''
        for arm in self.records.arguments(payload):
            let member = self.records.base(arm) == 'Option' ? self.records.arguments(arm).get(0) : arm
            if self.collection_literal_member(node, member):
                if hint != '':
                    return payload
                hint := member
        return hint == '' ? payload : hint

    fn sequence_type(self, node: Node, expected: string) -> string:
        let family = node.kind == 'ArrayLiteral' ? 'array' : 'list'
        let hint = ''
        let expected_family = self.records.base(expected)
        if expected_family == family or (family == 'list' and expected_family == 'array'):
            let element = self.records.arguments(expected).get(0)
            if node.children.len() == 0 or not element.contains('$'):
                hint := element
        let element = hint
        let deferred: list[Node] = []
        for item in node.children:
            if hint == '' and self.needs_collection_context(item, direct=true):
                deferred.append(item)
                continue
            let spread = item.kind == 'SpreadExpression' and family == 'list'
            let actual = spread ? self.list_spread_type(item, hint) : self.expression_type(item, hint)
            if actual == '':
                return ''
            let placed = actual
            if not spread and hint != '':
                placed := self.collection_placement(hint, actual, item)
                let target_family = self.records.base(hint)
                if (placed == actual and actual != hint and target_family in ['list', 'array', 'map', 'set'] and
                    self.records.base(actual) == target_family and self.records.accepts(hint, actual)):
                    placed := hint
            if placed == '':
                return ''
            if family == 'array' and hint != '' and not self.can_store(hint, placed, item):
                self.error(item.token, 'E0300', `Cannot assign {placed} to {hint}`)
                return ''
            if element != '' and element != placed:
                # Joining heterogeneous or widened collection elements is a separate semantic path.
                self.skip(item.token)
                return ''
            element := placed
        if element == '' or element == 'none':
            self.skip(node.token)
            return ''
        for item in deferred:
            let actual = self.expression_type(item, element)
            if actual == '':
                return ''
            if actual != element:
                self.error(item.token, 'E0300', `Cannot assign {actual} to {element}`)
                return ''
        let shape = family == 'array' ? [element, string(node.children.len())] : [element]
        return self.checked_collection(self.records.apply_type(family, shape), node.token)

    fn check_key_conversion(self, target: string, source: string, value: Node) -> bool:
        if not self.records.merges_key_values(target, source):
            return true
        if signed_integer_literal(value) is not None:
            return true
        self.error(value.token, 'E0300', `Converting {source} to {target} can merge different keys`)
        return false

    fn key_hint(self, hint: string, value: Node) -> string:
        if self.records.base(hint) != 'tuple' or value.kind != 'TupleLiteral':
            return self.expression_type(value, hint)
        let types: list[string] = []
        let fields = self.records.arguments(hint)
        for index in 0..value.children.len():
            let child = value.children.get(index)
            let wanted = index < fields.len() ? fields.get(index) : ''
            let actual = self.key_hint(wanted, child)
            if actual == '' or not self.check_key_conversion(wanted, actual, child):
                return ''
            types.append(self.fit_generic_argument(wanted, actual, child))
        let kind = self.records.apply_type('tuple', types)
        self.annotate(value, kind)
        return kind

    fn tuple_type(self, node: Node, expected: string) -> string:
        let types: list[string] = []
        let family = self.records.base(expected)
        let hints = family in ['tuple', 'tuple...', 'Entry'] ? self.records.arguments(expected) : []
        for index in 0..node.children.len():
            let hint = family == 'tuple...' ? hints.get(0) : index < hints.len() ? hints.get(index) : ''
            let value = node.children.get(index)
            let actual = self.expression_type(value, hint)
            if actual == '':
                return ''
            let kind = hint != '' ? self.fit_generic_argument(hint, actual, value) : actual
            if kind == '':
                return ''
            types.append(kind)
        let written = self.records.apply_type('tuple', types)
        if family == 'tuple...' and self.records.accepts(expected, written):
            return expected
        return written

    fn hash_collection_type(self, node: Node, expected: string) -> string:
        let family = node.kind == 'MapLiteral' ? 'map' : 'set'
        if node.children.len() == 0:
            if self.records.base(expected) in ['map', 'set']:
                return self.checked_collection(expected, node.token)
            self.skip(node.token)
            return ''
        let key = ''
        let value = ''
        let arguments = self.records.base(expected) == family ? self.records.arguments(expected) : []
        let key_hint = arguments.len() > 0 ? arguments.get(0) : ''
        let value_hint = arguments.len() > 1 ? arguments.get(1) : ''
        for entry in node.children:
            if family == 'map' and (entry.kind != 'MapEntry' or entry.children.len() != 2):
                self.skip(entry.token)
                return ''
            let first = family == 'map' ? entry.children.get(0) : entry
            let next = self.key_hint(key_hint, first)
            if next == '' or not self.check_key_conversion(key_hint, next, first):
                return ''
            let placed = self.collection_placement(key_hint, next, first)
            if placed == '' or key != '' and placed != key:
                self.skip(entry.token)
                return ''
            key := placed
            if family == 'map':
                let second = entry.children.get(1)
                let actual = self.expression_type(second, value_hint)
                if actual == '':
                    return ''
                let optional = self.records.base(value_hint) == 'Option' and self.records.accepts(value_hint, actual)
                let stored = optional ? value_hint : self.collection_placement(value_hint, actual, second)
                if stored == '' or value != '' and stored != value:
                    self.skip(entry.token)
                    return ''
                value := stored
        let kinds = family == 'map' ? [key, value] : [key]
        return self.checked_collection(self.records.apply_type(family, kinds), node.token)

    fn string_template(self, node: Node) -> string:
        for part in node.children:
            if part.kind == 'TemplateText':
                self.annotate(part, 'string')
                continue
            let kind = self.expression_type(part)
            if kind == '':
                return ''
            self.remember_text_evaluation(part, kind)
            if kind.contains('$'):
                self.defer_text_cast(kind)
                continue
            if text_scalar(refinement_storage(kind)):
                continue
            if self.composite_text_kind(kind):
                let shown = self.records.shown(kind, source_types=true)
                if not self.check_composite_text(kind, part.token, 'E0300', `string interpolation does not support value type {shown}`, {}):
                    return ''
                continue
            if self.text_container(kind, 0):
                continue
            let layout = self.classes.get(self.records.base(kind))
            if layout is ClassLayout:
                let owner = self.find_class_owner(layout, 'to_string', true)
                if owner is None:
                    continue
                if owner is ClassLayout and part.kind in ['Identifier', 'ClassMemberAccess']:
                    let method = owner.methods.get('to_string')
                    if method is ClassMethod and not method.is_static:
                        let signature = self.member_signature(kind, owner, method)
                        if signature.parameters.len() == 0 and signature.return_type == 'string':
                            self.track_blocking_call(part, method.signature)
                            continue
            if kind == 'none' or self.records.is_callable_kind(kind):
                self.error(part.token, 'E0300', `string interpolation does not support value type {self.records.shown(kind)}`)
            else:
                self.skip(part.token)
            return ''
        self.annotate(node, 'string', '@template')
        return 'string'

    fn defer_text_cast(self, kind: string, member: bool = false) -> None:
        let signature = self.current_signature
        if signature is Signature:
            let deferred = member ? signature.text_members : signature.text_casts
            if not deferred.contains(kind):
                deferred.append(kind)

    fn text_container(self, kind: string, depth: int64) -> bool:
        if depth >= 32:
            return false
        let family = self.records.base(kind)
        if family not in ['list', 'array', 'set', 'map', 'tuple', 'Option', 'Result', 'Union']:
            return false
        let parts = self.records.arguments(kind)
        let end = family == 'array' ? 1 : parts.len()
        for index in 0..end:
            let part = parts.get(index)
            if part != 'none' and not text_scalar(part) and not self.text_container(part, depth + 1):
                return false
        return true
