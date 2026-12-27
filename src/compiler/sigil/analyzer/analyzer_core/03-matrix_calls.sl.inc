    fn matrix_public(self, signature: Signature) -> bool:
        return signature.module_name == 'std.numbers.matrix' and signature.native_intrinsic == ''

    fn matrix_source_call(self, name: string) -> bool:
        return name in ['from_nested', 'from_rows', 'from_list', 'from_array', 'from_flat']

    fn matrix_operation(self, name: string) -> bool:
        return name in ['add', 'subtract', 'multiply', 'divide', 'matmul', 'minimum', 'maximum', 'less', 'less_equal',
                        'greater', 'greater_equal', 'atan2', 'isclose', 'is_nan', 'is_finite', 'equal', 'not_equal', 'where']

    fn matrix_operation_requirement(self, name: string) -> string:
        if name in ['atan2', 'isclose', 'is_nan', 'is_finite', 'linspace']:
            return 'floats'
        if name in ['add', 'subtract', 'multiply', 'divide', 'matmul', 'minimum', 'maximum', 'less', 'less_equal',
                    'greater', 'greater_equal', 'arange']:
            return 'numbers'
        return ''

    fn matrix_known_argument(self, argument: Node) -> string:
        let value = collection_argument(argument)
        let slot = value.kind == 'Identifier' ? self.lookup(value.value) : -1
        return slot < 0 ? '' : self.bindings.get(slot).type_name

    fn matrix_operation_context(self, signature: Signature, arguments: list[Node], positions: list[int64], expected: string) -> string:
        let name = signature.name
        let scalar = ''
        for index in 0..signature.parameter_types.len():
            let template = signature.parameter_types.get(index)
            let position = positions.get(index)
            if self.records.base(template) == 'Matrix' and self.records.arguments(template).get(0) == '$T' and position >= 0:
                let known = self.matrix_known_argument(arguments.get(position))
                let element = matrix_context(known, self.records)
                if element != '':
                    return element
                if scalar == '' and matrix_element(known):
                    scalar := known
        if name in ['add', 'subtract', 'multiply', 'matmul', 'minimum', 'maximum', 'atan2', 'where']:
            let target = self.records.base(expected) == 'Result' ? self.records.arguments(expected).get(0) : expected
            let element = matrix_context(target, self.records)
            if element != '':
                return element
        return name == 'where' ? (scalar == '' ? 'float64' : scalar) : ''

    fn matrix_elements_valid(self, name: string, element: string, requirement: string, token: Token) -> bool:
        let accepted = match requirement:
            'floats' => floating_type(element)
            'a mask' => element == 'bool'
            'numbers' => matrix_element(element) and element != 'bool'
            _ => true
        if accepted:
            return true
        let help = match requirement:
            'floats' => 'Convert the matrix first, as in `try m.convert[float64]()`'
            'a mask' => 'Compare the elements first, as in `matrix.greater(m, 0)`'
            _ => 'Use a matrix with a written numeric element type'
        self.error(token, 'E0300', `matrix.{name} needs {requirement}, not Matrix[{element}]`, help=help)
        return false

    fn matrix_argument_scalar(self, value: Node, actual: string, matrix: string) -> bool:
        let kind = self.records.arguments(matrix).get(0)
        if actual != kind and argument_rank(value) == 0 and not self.is_numeric_choice(value, kind):
            self.error(value.token, 'E0300', `Cannot use {self.records.shown(actual)} with {self.records.shown(matrix)}`,
                       help=''.join(['Convert it explicitly, as in `', kind, '(value)`']))
            return false
        let placed = self.place_matrix_value(value, actual, kind)
        if placed == '':
            return false
        self.annotate(value, placed, '@matrix-scalar', matrix)
        return true

    fn matrix_literal_source_mode(self, node: Node) -> string:
        if node.kind in ['ListLiteral', 'ArrayLiteral']:
            let mode = 'empty'
            for child in node.children:
                let found = self.matrix_literal_source_mode(child)
                if found == '':
                    return ''
                if found == 'float' or found == 'int' and mode == 'empty':
                    mode := found
            return mode
        if signed_integer_literal(node) is not None:
            return 'int'
        let leaf = node
        loop leaf.children.len() == 1 and (leaf.kind == 'Parenthesized' or leaf.kind == 'UnaryExpression' and leaf.token.kind in ['+', '-']):
            leaf := leaf.children.get(0)
        return leaf.kind == 'FloatLiteral' ? 'float' : ''

    fn matrix_literal_source_hint(self, node: Node, element: string) -> string:
        if node.kind not in ['ListLiteral', 'ArrayLiteral']:
            return element
        let contents = node.children.len() == 0 ? element : self.matrix_literal_source_hint(node.children.get(0), element)
        return node.kind == 'ListLiteral' ? self.records.apply_type('list', [contents]) :
               self.records.apply_type('array', [contents, string(node.children.len())])

    fn matrix_call_context(self, signature: Signature, arguments: list[Node], positions: list[int64], expected: string,
                           bindings: map[string, string], fixed: map[string, string]) -> None:
        let name = signature.name
        let source = self.matrix_source_call(name)
        if self.matrix_operation(name):
            if bindings.get('$T', '') == '':
                let context = self.matrix_operation_context(signature, arguments, positions, expected)
                if context != '':
                    bindings.set('$T', context)
                    fixed.set('$T', context)
            return
        if not source and name not in ['scalar', 'zeros', 'ones', 'full', 'full_like', 'arange', 'linspace', 'eye']:
            return
        let element = bindings.get('$T', '')
        if element == '':
            if name == 'full_like':
                if positions.get(0) < 0:
                    return
                element := matrix_context(self.matrix_known_argument(arguments.get(positions.get(0))), self.records)
                if element == '':
                    return
            else:
                let target = self.records.base(expected) == 'Result' ? self.records.arguments(expected).get(0) : expected
                let contextual = matrix_context(target, self.records)
                element := contextual == '' ? 'float64' : contextual
            fixed.set('$T', element)
            bindings.set('$T', element)
        if source and positions.get(0) >= 0:
            let value = collection_argument(arguments.get(positions.get(0)))
            let mode = self.matrix_literal_source_mode(value)
            if mode == 'empty' or mode == 'float' and floating_type(element):
                let hint = self.matrix_literal_source_hint(value, element)
                fixed.set('$V', hint)
                bindings.set('$V', hint)

    fn matrix_source_valid(self, name: string, element: string, source: string, node: Node) -> bool:
        let leaf = source
        let depth: int64 = 0
        let family = self.records.base(source)
        loop self.records.base(leaf) in ['list', 'array']:
            depth += 1
            leaf := self.records.arguments(leaf).get(0)
        if leaf.starts_with('$') or element.starts_with('$'):
            return true
        let wanted_depth: int64 = name == 'from_nested' ? 0 : name == 'from_rows' ? 2 : 1
        if (depth == 0 or wanted_depth != 0 and wanted_depth != depth or
            name == 'from_list' and family == 'array' or name == 'from_array' and family != 'array'):
            let wanted = match name:
                'from_array' => 'an array of numbers'
                'from_flat' => 'one list or array of numbers'
                'from_list' => 'a list of numbers'
                'from_rows' => 'rows of numbers'
                _ => 'nested lists or arrays'
            let example = name in ['from_rows', 'from_nested'] ? '[[1, 2], [3, 4]]' : name == 'from_array' ? '![1, 2, 3]' : '[1, 2, 3]'
            let other = depth > 1 ? 'from_nested' : family == 'array' ? 'from_array' : 'from_list'
            let help = depth == 0 ? ''.join(['Pass a value such as `', example, '`']) : ''.join(['Use `matrix.', other, '` for this value'])
            self.error(node.token, 'E0307', `matrix.{name} expects {wanted}, not {self.records.shown(source)}`, help=help)
            return false
        if leaf == element or integer_type(leaf) and element != 'bool' or element == 'float64' and leaf == 'float32':
            return true
        let message = matrix_element(leaf) ? `cannot convert {leaf} values to {element}` : `cannot read values of type {self.records.shown(leaf)}`
        let help = matrix_element(leaf) ? `Convert them first, or ask for a matrix of {leaf}` :
                   ''.join(['Convert them first, as in `', element, '(value)`'])
        self.error(node.token, 'E0307', `matrix.{name} {message}`, help=help)
        return false
