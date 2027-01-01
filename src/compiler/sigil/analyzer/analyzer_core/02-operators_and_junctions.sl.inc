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
        if node.kind == 'Parenthesized' or node.kind == 'UnaryExpression' and node.token.kind in ['+', '-', '~']:
            return self.literal_arithmetic(node.children.get(0))
        return (node.kind == 'BinaryExpression' and node.token.kind in ['+', '-', '*', '/', '//', '%', '**'] and
                self.literal_arithmetic(node.children.get(0)) and self.literal_arithmetic(node.children.get(1)))

    fn json_comparison_literal(self, source: Node) -> bool:
        let node = source
        loop node.kind == 'Parenthesized':
            node := node.children.get(0)
        return node.kind in ['ListLiteral', 'MapLiteral'] or node.kind == 'SetLiteral' and node.children.len() == 0

    fn json_comparison_context(self, kind: string, operand: Node) -> string:
        let payload = kind
        loop payload != JSON_TYPE and self.records.base(payload) == 'Option':
            payload := self.records.arguments(payload).get(0)
        return payload == JSON_TYPE and self.json_comparison_literal(operand) ? JSON_TYPE : ''

    # Contextualize an empty operand only when its shape picks a unique
    # member. Ambiguous literals still need an explicit type annotation.
    fn comparison_collection_context(self, expected: string, operand: Node) -> string:
        if self.records.base(expected) != 'Union':
            return self.collection_context(expected)
        let family = match operand.kind:
            'ListLiteral' => 'list'
            'ArrayLiteral' => 'array'
            'MapLiteral' => 'map'
            'SetLiteral' => 'set'
            _ => ''
        let candidate = ''
        for member in self.records.arguments(expected):
            if self.records.base(member) == family:
                if candidate != '':
                    return ''
                candidate := member
        return candidate

    fn held_comparison(self, target: string, actual: string, operand: Node) -> bool:
        if self.records.base(target) != 'Option':
            return false
        if self.can_store(target, actual, operand):
            return true
        let payload = self.records.arguments(target).get(0)
        # Equality reads the storage value without constructing a new
        # refined value or running its condition on the other operand.
        if payload.starts_with('.refined.'):
            return self.records.accepts(refinement_storage(payload), actual)
        return payload == 'int8' and self.can_store('int8', actual, operand)

    fn comparison_operand(self, value: Node, hint: string, compare: bool) -> string:
        if not compare or value.kind != 'RecordLiteral':
            return self.expression_type(value, hint)
        # The other side can supply generic arguments for an empty field.
        self.open_depth += 1
        let kind = self.expression_type(value, hint)
        self.open_depth -= 1
        return kind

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
        let target = self.floating_literal_target(expected)
        let real = floating_type(target) and self.literal_arithmetic(node)
        if real and self.exact_real_expression(node, target):
            return target
        let widen = target == 'float64' and real
        let matrix_receiver = rhs.kind == 'Identifier' ? self.lookup(rhs.value) : -1
        let wide_choice = (not compare and matrix_receiver >= 0 and self.bindings.get(matrix_receiver).type_name == 'float64' and
                           self.is_numeric_choice(lhs, 'float64'))
        let contextual = lhs.kind in ['BinaryExpression', 'Parenthesized'] and matrix_context(expected, self.records) != ''
        let matrix_hint = contextual or lhs.kind == 'MatrixLiteral' ? (matrix_receiver >= 0 and self.records.base(self.bindings.get(matrix_receiver).type_name) == 'Matrix' ?
                          self.bindings.get(matrix_receiver).type_name : expected) : ''
        let hint = matrix_hint != '' ? matrix_hint : widen or wide_choice ? '@wide-float' : right_index >= 0 ? self.optional_comparison_hint(self.bindings.get(right_index).type_name, lhs) : ''
        let presence_test = operator in ['==', '!=', 'IS'] and (lhs.kind == 'NoneLiteral' or rhs.kind == 'NoneLiteral')
        let left_empty = self.needs_collection_context(lhs, direct=true) and not self.needs_collection_context(rhs, direct=true)
        let left_json_literal = self.json_comparison_literal(lhs) and not self.json_comparison_literal(rhs)
        let defer_left = compare and (left_empty or left_json_literal)
        let left_start = self.annotations.len()
        let left = defer_left ? '' : presence_test ? self.option_storage_type(lhs) : self.comparison_operand(lhs, hint, compare)
        let left_end = self.annotations.len()
        let left_open = self.open_result_issue(lhs, left)
        if left_open is AnalysisIssue:
            self.errors.append(left_open)
            return ''
        let short_circuit = operator in ['AND', 'OR']
        let previous = short_circuit ? self.copy_narrowing(self.narrowed) : {}
        let before_right = short_circuit ? self.copy_integers() : {}
        if short_circuit:
            self.apply_condition_facts(lhs, operator == 'AND')
        let right_matrix = rhs.kind == 'MatrixLiteral' and self.records.base(left) == 'Matrix'
        let right_json = compare ? self.json_comparison_context(left, rhs) : ''
        let right_collection = (right_json != '' ? right_json :
            compare and self.needs_collection_context(rhs, direct=true) ? self.comparison_collection_context(left, rhs) : '')
        let contextual_matrix = (not compare and rhs.kind in ['MatrixLiteral', 'BinaryExpression', 'Parenthesized'] and
                                 matrix_element(matrix_context(expected, self.records)))
        let right_hint = (right_matrix ? left : contextual_matrix ? expected : widen ? '@wide-float' : right_collection != '' ? right_collection :
                          compare ? self.optional_comparison_hint(left, rhs) :
                          left == 'float64' and (self.literal_arithmetic(rhs) or self.is_numeric_choice(rhs, left)) ? '@wide-float' : '')
        let initial = self.initialized_fields
        let assigned = self.assigned_fields
        if short_circuit and self.constructor:
            let _ = self.branch_fields()
        if left == '' and not defer_left and not presence_test and self.errors.len() > 0 and self.needs_collection_context(rhs, direct=true):
            return ''
        let right = presence_test ? self.option_storage_type(rhs) : self.comparison_operand(rhs, right_hint, compare)
        if defer_left and right != '':
            let json_hint = self.json_comparison_context(right, lhs)
            let literal_hint = self.optional_comparison_hint(right, lhs)
            left := self.expression_type(lhs, json_hint != '' ? json_hint :
                literal_hint != '' ? literal_hint : self.comparison_collection_context(right, lhs))
        if short_circuit:
            self.narrowed := self.common_narrowing([previous, self.narrowed])
            # Junctions distribute eagerly. Only scalar booleans can skip the RHS.
            if left == 'bool' and right == 'bool':
                if self.constructor:
                    self.restore_fields((initial, assigned))
                if lhs.kind != 'BooleanLiteral':
                    self.known_integers := self.common_integers([before_right, self.known_integers], self.bindings.len())
                else if (lhs.value == 'true') == (operator == 'OR'):
                    self.known_integers := before_right
        let right_open = self.open_result_issue(rhs, right)
        if right_open is AnalysisIssue:
            self.errors.append(right_open)
            return ''
        if left == '' or right == '':
            return ''
        # The left side is typed first. A collection of written numbers there
        # takes the element type of the right side, as it does on the right.
        if (compare and not defer_left and left != right and
            self.records.base(left) in ['list', 'array', 'set', 'tuple'] and self.written_numbers(right, lhs)):
            # Codegen keeps the first type of a value, so forget the first reading.
            for _ in left_start..left_end:
                self.annotations.remove(left_start)
            left := self.expression_type(lhs, right)
        if compare and (lhs.kind == 'RecordLiteral' or rhs.kind == 'RecordLiteral') and (self.is_open(left) or self.is_open(right)):
            let kinds = [left, right]
            self.close_open_arms([lhs, rhs], kinds)
            left := kinds.get(0)
            right := kinds.get(1)
            if self.is_open(left) or self.is_open(right):
                let unresolved = self.is_open(left) ? lhs : rhs
                if not self.reject_open_literal(unresolved, '', []):
                    self.error(unresolved.token, 'E0373', 'Cannot infer the type of the comparison operand')
                return ''
        if compare and left != right and self.records.enum_type(left) is not None:
            let resolved = self.join_enum_choices(left, right)
            if resolved != '' and not resolved.contains('Unknown'):
                if resolved != left:
                    self.place_enum_choice(lhs, resolved)
                    left := resolved
                if resolved != right:
                    self.place_enum_choice(rhs, resolved)
                    right := resolved
        let presence = ((left == 'none' and self.records.base(right) != 'Union') or
                        (right == 'none' and self.records.base(left) != 'Union'))
        if compare and not presence and (not self.supports_comparing_tasks(left, node.token) or not self.supports_comparing_tasks(right, node.token)):
            return ''
        if (operator != 'IS' and (self.records.base(left) == 'Matrix' or self.records.base(right) == 'Matrix') and
            not self.records.junction(left) and not self.records.junction(right)):
            return self.matrix_binary(node, left, right)
        if self.records.junction(left) or self.records.junction(right):
            let adapted_right = self.adapt_junction_operand(rhs, right, self.operand_number(operator, left))
            if adapted_right == '':
                return ''
            let adapted_left = adapted_right == right ? self.adapt_junction_operand(lhs, left, self.operand_number(operator, right)) : left
            if adapted_left == '':
                return ''
            return self.junction_binary(node, adapted_left, adapted_right, 0)
        let real_operation = compare or operator in ['+', '-', '*', '/']
        # A complex component and the floating arm of an optional or
        # union comparison determine the literal precision on the other side.
        if left == 'float32' and (real_operation and right == 'complex' or compare and self.floating_literal_target(right) == 'float64'):
            if self.literal_arithmetic(lhs):
                if not self.place_numeric_literals('float64', left, lhs):
                    return ''
                left := 'float64'
        if right == 'float32' and (real_operation and left == 'complex' or compare and self.floating_literal_target(left) == 'float64'):
            if self.literal_arithmetic(rhs):
                if not self.place_numeric_literals('float64', right, rhs):
                    return ''
                right := 'float64'
        let kind = self.scalar_binary(node, left, right)
        # An all-literal true division rounds in the enclosing floating context.
        return widen and operator == '/' and kind == 'float32' ? 'float64' : kind

    fn exact_matrix_choice(self, node: Node, element: string) -> bool:
        if node.kind == 'Parenthesized':
            return self.exact_matrix_choice(node.children.get(0), element)
        if node.kind == 'TernaryExpression':
            return self.exact_matrix_choice(node.children.get(1), element) and self.exact_matrix_choice(node.children.get(2), element)
        if node.kind == 'MatchExpression':
            for index in 1..node.children.len():
                let arm = node.children.get(index)
                if not self.exact_matrix_choice(arm.children.get(arm.children.len() - 1), element):
                    return false
            return true
        let number = signed_integer_literal(node)
        if number is not None and not matrix_integer_exact(number ?? 0, element):
            self.error(node.token, 'E0380', `{element} cannot hold {number ?? 0} exactly`,
                       help='Choose a wider element type, or write the rounded value as a float')
            return false
        return true

    fn place_matrix_value(self, node: Node, source: string, element: string) -> string:
        if source == '':
            return ''
        let number = signed_integer_literal(node)
        let choice = self.is_numeric_choice(node, element)
        if floating_type(element) and not self.exact_matrix_choice(node, element):
            return ''
        if element != 'bool' and (choice or number is not None or node.kind == 'FloatLiteral' and floating_type(element)):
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
        let failed = false
        for index in 0..(node.children.len() - 1):
            let value = node.children.get(index)
            let actual = self.expression_type(value, element)
            if actual == '' and self.errors.len() != 0:
                failed := true
                continue
            if self.place_matrix_value(value, actual, element) == '':
                return ''
        if failed:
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
            if self.records.base(left_kind) in ['Option', 'Union'] or self.records.base(right_kind) in ['Option', 'Union']:
                return self.scalar_binary(node, left_kind, right_kind)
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
            let element = self.records.shown(left.starts_with('$') ? left : right, source_types=true)
            let first = self.records.shown(left_kind, source_types=true)
            let second = self.records.shown(right_kind, source_types=true)
            self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {first} and {second}`,
                       help=`{element} can be bool; use a matrix with a written element type`)
            return ''
        if not left_matrix and matrix_element(left) and matrix_element(right) and right != 'bool' and argument_rank(lhs) > 0:
            left := self.place_matrix_value(lhs, left, right)
        if not right_matrix and matrix_element(right) and matrix_element(left) and left != 'bool' and argument_rank(rhs) > 0:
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
        if operator == '/' and not right_matrix and self.zero_divisor(rhs):
            self.error(node.token, 'E0380', 'Division by zero')
            return ''
        if not self.check_matrix_shapes(node, [lhs, rhs], [left_matrix, right_matrix], false):
            return ''
        let element = operator == '/' and not floating_type(left) ? 'float64' : left
        return self.records.apply_type('Matrix', [element])

    fn missing_arithmetic(self, node: Node, kind: string, method: string, message: string) -> string:
        let receiver = self.records.shown(kind, source_types=true)
        let owner = self.records.root_method(kind, method)
        let parameters = method == 'negate' ? 'self' : 'self, other: Self'
        let declaration = `fn {method}({parameters}) -> Self`
        let tick = '`'
        if owner is ClassLayout:
            self.error(node.token, 'E0300', message,
                       note=`'{receiver}.{method}' does not have the signature that the operator calls`,
                       help=`Declare it as {tick}{declaration}{tick}, or call the method`)
        else if self.classes.get(self.records.base(kind)) is ClassLayout:
            self.error(node.token, 'E0300', message, note=`'{receiver}' has no method '{method}'`,
                       help=`Declare {tick}{declaration}{tick} in '{receiver}'`)
        else:
            self.error(node.token, 'E0300', message)
        return ''

    fn compared_storage_name(self, kind: string) -> string:
        if self.records.base(kind) == 'list':
            let element = refinement_storage(self.records.arguments(kind).get(0))
            return `list[{self.records.shown(element)}]`
        return self.records.shown(kind, source_types=true)

    fn scalar_binary(self, node: Node, left_kind: string, right_kind: string, distributed: bool = false) -> string:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let operator = node.token.kind
        if operator == 'IS':
            return self.identity_type(node, left_kind, right_kind, distributed)
        let left = self.records.base(right_kind) in ['Option', 'Union'] ? left_kind : refinement_storage(left_kind)
        let right = self.records.base(left_kind) in ['Option', 'Union'] ? right_kind : refinement_storage(right_kind)
        let widened = byte_arithmetic(operator, left, right)
        (left, right) := self.place_byte_operands(lhs, rhs, operator, left, right)
        if not distributed and not widened:
            (left, right) := self.place_computed_operands(lhs, rhs, left, right)
            if left == '' or right == '':
                return ''
        if operator == 'AND' or operator == 'OR':
            if left != 'bool' or right != 'bool':
                let name = operator == 'AND' ? 'and' : 'or'
                self.error(node.token, 'E0300', `Logical operator '{name}' requires bool operands`)
                return ''
            return 'bool'
        let with_complex = (left == 'complex' or right == 'complex') and numeric_type(left) and numeric_type(right)
        if not (distributed or widened or with_complex) and numeric_type(left) and numeric_type(right) and left != right:
            let left_float = floating_type(left) and argument_rank(lhs) == 1
            let right_float = floating_type(right) and argument_rank(rhs) == 1
            let left_integer = signed_integer_literal(lhs) is not None
            let right_integer = signed_integer_literal(rhs) is not None
            let left_literal = left_integer or left_float
            let right_literal = right_integer or right_float
            if left == 'int64' and right_integer and self.is_numeric_choice(lhs, left):
                right := left
            else if right == 'int64' and left_integer and self.is_numeric_choice(rhs, right):
                left := right
            else if self.is_numeric_choice(rhs, left):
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
            let union_equality = equality and ((self.records.base(left) == 'Union' and self.records.accepts(left, right)) or
                                                (self.records.base(right) == 'Union' and self.records.accepts(right, left)))
            let option_equality = equality and (self.held_comparison(left, right, rhs) or self.held_comparison(right, left, lhs))
            if (not union_equality and not option_equality and (left != right or self.classes.get(self.records.base(left)) is ClassLayout) and
                (self.records.contains_class(left) or self.records.contains_class(right))):
                return self.compare_classes(node, left, right, equality)
            if equality and (not self.require_equality(left, node.token) or left != right and not self.require_equality(right, node.token)):
                return ''
            let widened_float = not distributed and equality and floating_type(left) and floating_type(right)
            if union_equality or equality and self.records.same_list_storage(left, right):
                return 'bool'
            let ordered = self.records.orderable(left, self.active_generics)
            if (left != right and not widened_float and not option_equality and not (equality and with_complex)) or (not equality and not ordered):
                let first = self.method_value_label(lhs, self.compared_storage_name(left))
                let second = self.method_value_label(rhs, self.compared_storage_name(right))
                self.error(node.token, 'E0300', `Cannot compare {first} with {second}`,
                           note=equality ? self.comparison_choices(left, right) : '', help=self.operand_call_help(lhs, rhs))
                return ''
            return 'bool'
        let method = arithmetic_method(operator)
        if method != '' and left == right and self.records.protocol_layout(left) is RecordLayout:
            let name = self.records.shown(left, source_types=true)
            self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {name} and {name}`,
                       note=`Two values of '{name}' can have different types, which have no '{method}' together`,
                       help='Use a type parameter with a bound, whose values have one type')
            return ''
        if method != '' and self.records.record_arithmetic(left, method) is Signature:
            if left != right:
                self.error(node.token, 'E0300',
                           `Cannot perform operation '{operator}' between {self.records.shown(left, source_types=true)} and {self.records.shown(right, source_types=true)}`)
                return ''
            let protocol_name = method == 'add' ? 'Addable' : 'Subtractable'
            let problem = self.records.value_conformance(left, protocol_name, self.active_generics)
            if problem != '':
                self.error(node.token, 'E0300',
                           `Cannot perform operation '{operator}' between {self.records.shown(left, source_types=true)} and {self.records.shown(right, source_types=true)}`,
                           note=problem)
                return ''
            if not distributed:
                self.annotate(node, left, '@record-arithmetic', method)
            return left
        if self.records.contains_class(left) or self.records.contains_class(right):
            let owner = self.records.root_method(left, method)
            if owner is ClassLayout and self.records.has_core_method(left, method, allow_user_effects=true):
                let declared = owner.methods.get(method)
                if declared is ClassMethod:
                    if not self.check_derived_use(left, owner, declared, node.token):
                        return ''
                    let signature = self.member_signature(left, owner, declared)
                    if self.records.accepts(signature.parameter_types.get(0), right):
                        if not self.require_call_effects(signature.effects, node.token):
                            return ''
                        self.track_blocking_call(node, declared.signature)
                        if not distributed:
                            self.annotate(node, signature.return_type, '@class-arithmetic', method)
                        return signature.return_type
                    let expected = self.records.shown(signature.parameter_types.get(0), source_types=true)
                    let actual = self.records.shown(right, source_types=true)
                    let parameter = signature.parameters.get(0).value
                    self.error(rhs.token, 'E0307', `Argument 1 expects {expected}, got {actual}`,
                               note=`Parameter '{parameter}' is declared as {expected}`, help=`Pass a value of type {expected}`)
                    return ''
            if method != '':
                let first = self.records.shown(left, source_types=true)
                let second = self.records.shown(right, source_types=true)
                return self.missing_arithmetic(node, left, method, `Cannot perform operation '{operator}' between {first} and {second}`)
            self.skip(node.token)
            return ''
        if self.records.base(left) == 'Union' or self.records.base(right) == 'Union':
            if operator in ['+', '-', '*', '/', '//', '%', '**']:
                self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {self.records.shown(left, source_types=true)} and {self.records.shown(right, source_types=true)}`)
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
        if left.starts_with('$'):
            let bound = match operator:
                '+' => 'Addable'
                '-' => 'Subtractable'
                '*' => 'Multipliable'
                '/' => 'Divisible'
                _ => ''
            if left == right and bound != '' and self.records.covers(left, bound, self.active_generics):
                self.annotate(node, left, '@generic-arithmetic', arithmetic_method(operator))
                return left
            if bound != '' and not self.records.covers(left, bound, self.active_generics):
                let parameter = self.records.shown(left, source_types=true)
                let other = self.records.shown(right, source_types=true)
                self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {parameter} and {other}`,
                           note=`'{parameter}' can be a type without '{method}'`, help=self.records.core_bound_visible(bound) ? `Declare it as [{parameter}: {bound}]` : '')
                return ''
        if left != right or not numeric_type(left):
            if self.method_value_reads.get(purity_site(lhs)) is string:
                left := self.method_value_label(lhs, self.records.shown(left))
            if self.method_value_reads.get(purity_site(rhs)) is string:
                right := self.method_value_label(rhs, self.records.shown(right))
            let first = self.records.shown(left, source_types=true)
            let second = self.records.shown(right, source_types=true)
            let help = self.operand_call_help(lhs, rhs)
            let record_layout = self.records.get(left)
            if left == right and record_layout is RecordLayout and operator in ['+', '-']:
                let protocol_name = operator == '+' ? 'Addable' : 'Subtractable'
                help := ''.join(['Write `@derive(', protocol_name, ')` before ', `'{record_layout.source_name}'`])
            self.error(node.token, 'E0300', `Cannot perform operation '{operator}' between {first} and {second}`, help=help)
            return ''
        if bitwise and not integer_type(left):
            self.error(node.token, 'E0300', `Operator '{operator}' requires integer operands`)
            return ''
        if left == 'complex' and (operator == '//' or operator == '%'):
            self.error(node.token, 'E0300', `Operator '{operator}' does not support complex operands`)
            return ''
        if operator == '/' or operator == '//' or operator == '%':
            if self.zero_divisor(rhs):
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

    fn comparison_choices(self, left: string, right: string) -> string:
        for kind in [left, right]:
            let family = self.records.base(kind)
            if family not in ['Union', 'Option']:
                continue
            let names = self.pattern_names(self.union_members(kind))
            let last = names.pop() ?? ''
            if family == 'Option':
                names.insert(0, 'None')
            return `{self.records.shown(kind, source_types=true)} can only be {', '.join(names)} or {last}`
        return ''

    fn compare_classes(self, node: Node, left: string, right: string, equality: bool) -> string:
        let receiver = self.classes.get(self.records.base(left))
        let other = self.classes.get(self.records.base(right))
        if receiver is not ClassLayout or other is not ClassLayout:
            self.error(node.token, 'E0300', `Cannot compare {self.records.shown(left, source_types=true)} with {self.records.shown(right, source_types=true)}`)
            return ''
        if equality:
            for layout in (receiver.name == other.name ? [receiver] : [receiver, other]):
                if not self.require_equality(layout.self_kind, node.token):
                    return ''
            if left == right:
                return 'bool'
        else if left == right:
            if not left.contains('$') or not self.records.has_core_method(left, 'compare'):
                return self.ordered_comparison(node.token, left)
            let shown = self.records.shown(left, source_types=true)
            self.check_order_effects(left, node.token, 'E0300', `Cannot compare {shown} with {shown}`)
            return 'bool'
        self.error(node.token, 'E0300', `Cannot compare {self.records.shown(left, source_types=true)} with {self.records.shown(right, source_types=true)}`)
        return ''

    fn homogeneous_number(self, kind: string, depth: int64) -> string:
        if depth >= 32:
            return ''
        if not self.records.junction(kind):
            return kind in ['byte', 'int8', 'int32', 'int64', 'float32', 'float64', 'complex'] ? kind : ''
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
        if self.computed_literal(node):
            return self.place_computed_literal(node, actual, target)
        let chain: list[Node] = []
        let literal_node = node
        loop literal_node.kind == 'Parenthesized' or literal_node.kind == 'UnaryExpression' and literal_node.token.kind in ['-', '+', '~']:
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
            if node.token.kind != 'IS' and (self.records.base(left) == 'Matrix' or self.records.base(right) == 'Matrix'):
                if node.token.kind in ['==', '!=']:
                    return self.matrix_binary(node, left, right)
                let first = self.records.shown(left, source_types=true)
                let second = self.records.shown(right, source_types=true)
                self.error(node.token, 'E0300', `Cannot perform operation '{node.token.kind}' between {first} and {second}`,
                           help='Compute each value before the junction holds it')
                return ''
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

    fn chained_comparison(self, node: Node) -> string:
        let operators = node.children.get(0).children
        let operands = node.children.get(1).children
        let kinds: list[string] = []
        let literals: list[bool] = []
        let governing = ''
        # The first pair always runs. Each following operand runs only
        # when every earlier comparison succeeded. Keep facts shared by
        # all exits, including the paths that skip assignments in a suffix.
        let branches: list[map[int64, string]] = []
        let numbers: list[map[int64, int64]] = []
        let pending: list[set[int64]] = []
        let outer = self.bindings.len()
        let deferred = false
        let fields = (self.initialized_fields, self.assigned_fields)
        let failed = false
        for index in 0..operands.len():
            let operand = operands.get(index)
            if index == 2 and self.constructor:
                fields := self.branch_fields()
            if index >= 2:
                branches.append(self.copy_narrowing(self.narrowed))
                numbers.append(self.copy_integers())
                if self.deferred_comptime:
                    pending.append(self.copy_pending(self.pending_integer_bindings))
                self.conditional_value_depth += 1
            if self.pending_integer(operand):
                deferred := true
            if deferred and operand.kind == 'UnaryExpression' and operand.token.kind in ['++', '--']:
                let binding = self.lookup(operand.children.get(0).value)
                if binding >= 0 and self.known_integers.contains(binding):
                    self.pending_integer_bindings.add(binding)
                    let _ = self.known_integers.remove(binding)
            let kind = self.expression_type(operand)
            if index >= 2:
                self.conditional_value_depth -= 1
            if kind == '':
                if self.errors.len() == 0:
                    return ''
                failed := true
                continue
            # A chained comparison reads a refinement as its underlying type.
            let storage = refinement_storage(kind)
            kinds.append(storage)
            let numeric_literal = self.comparison_literal(operand)
            literals.append(numeric_literal)
            if not numeric_literal and governing == '':
                governing := storage
        if failed:
            return ''
        branches.append(self.narrowed)
        numbers.append(self.known_integers)
        self.narrowed := self.common_narrowing(branches)
        self.known_integers := self.common_integers(numbers, outer)
        if self.deferred_comptime:
            pending.append(self.pending_integer_bindings)
            self.pending_integer_bindings := self.merge_pending(pending, numbers, outer)
        if self.constructor and operands.len() > 2:
            self.restore_fields(fields)
        if governing == '' and kinds.contains('float32'):
            governing := 'float32'
        # An operand is evaluated once, so a literal uses the same width on both sides.
        if governing in ['byte', 'int8', 'int32', 'int64', 'float32', 'float64']:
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
            # Every pair must have one ordered type, even when a standalone
            # comparison of these operands would distribute over a junction.
            if left != right and governing != '':
                self.error(operator.token, 'E0300', `Cannot compare {self.records.shown(left, source_types=true)} with {self.records.shown(right, source_types=true)}`)
                return ''
            if index == 0 and self.ordered_comparison(operator.token, left) == '':
                return ''
        return 'bool'

    fn zero_divisor(self, rhs: Node) -> bool:
        if rhs.kind == 'FloatLiteral':
            return match float64.parse(rhs.value.replace('_', '')):
                Ok(number) => number == 0.0
                Err(_) => false
        let negative = rhs.kind == 'UnaryExpression' and rhs.token.kind == '-' and rhs.children.get(0).kind == 'IntegerLiteral'
        return (rhs.kind == 'IntegerLiteral' or negative) and (self.integer_constant(rhs) ?? 1) == 0
