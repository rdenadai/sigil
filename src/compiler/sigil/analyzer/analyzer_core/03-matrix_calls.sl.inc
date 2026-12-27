    fn matrix_public(self, signature: Signature) -> bool:
        return signature.module_name == 'std.numbers.matrix' and signature.native_intrinsic == ''

    fn matrix_source_call(self, name: string) -> bool:
        return name in ['from_nested', 'from_rows', 'from_list', 'from_array', 'from_flat']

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
        if not source and name not in ['scalar', 'zeros', 'ones', 'full', 'full_like', 'arange', 'linspace', 'eye']:
            return
        let element = bindings.get('$T', '')
        if element == '':
            if name == 'full_like':
                if positions.get(0) < 0:
                    return
                let reference = collection_argument(arguments.get(positions.get(0)))
                let slot = reference.kind == 'Identifier' ? self.lookup(reference.value) : -1
                if slot < 0:
                    return
                element := matrix_context(self.bindings.get(slot).type_name, self.records)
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
