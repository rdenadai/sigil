    fn fail(self, node: Node, cause: string) -> None:
        let caught = false
        for frame in self.tries:
            caught := caught or frame.catches
        let reason = caught ? `when {cause} fails` : `when {cause} leaves the function`
        self.travel(OwnershipPath(self.snapshot(self.places), node.token, reason), -1, true, false)

    fn maybe(self, operand: Node, position: string, otherwise: string) -> None:
        let before = self.snapshot(self.places)
        self.expression(operand, position)
        let paths = [OwnershipPath(self.places, operand.token, 'when this operand runs'),
                     OwnershipPath(before, operand.token, otherwise)]
        let _ = self.merge_paths(paths)

    fn ternary_expression(self, node: Node, position: string) -> None:
        let condition = node.children.get(0)
        self.expression(condition, 'read')
        let before = self.snapshot(self.places)
        let text = self.condition_name(condition)
        let first = node.children.get(1)
        let second = node.children.get(2)
        self.expression(first, position)
        let taken = OwnershipPath(self.places, first.token, `when {text} is true`)
        self.places := before
        self.expression(second, position)
        let _ = self.merge_paths([taken, OwnershipPath(self.places, second.token, `when {text} is false`)])

    fn chained_comparison(self, node: Node) -> None:
        let values = node.children.get(1).children
        self.together([values.get(0), values.get(1)])
        for index in 2..values.len():
            let previous = values.get(index - 1)
            let held: list[Node] = []
            for variable in self.passed(previous):
                let place = self.places.get(variable.value)
                if place is OwnedPlace and place.ended is None:
                    held.append(variable)
            self.maybe(values.get(index), 'read', 'when the comparison before it is false')
            for variable in held:
                let place = self.places.get(variable.value)
                if place is OwnedPlace and place.ended is not None:
                    self.use(variable, 'read')

    fn expression(self, node: Node, position: string) -> None:
        if self.result.unsupported is not None:
            return
        if node.kind in ['FunctionDeclaration', 'LambdaExpression']:
            if node.kind == 'FunctionDeclaration':
                self.local_names.add(node.value)
            let inner = self.nested_walker()
            inner.scope := node.kind == 'FunctionDeclaration' ? `{self.scope}.local.{node.token.line}.{node.token.column}` : `{self.scope}.lambda`
            let headed = node.children.len() >= 3 and node.children.get(0).kind == 'Parameters'
            let parameters: list[Node] = headed ? node.children.get(0).children : []
            let body = headed ? node.children.get(2).children : node.children
            let routine = Signature(node.value, node.token, parameters, [], 'none', body, self.active_generics)
            let checked = inner.run(routine)
            self.include_nested(checked)
            return
        if node.kind == 'Identifier':
            self.use(node, position)
            return
        if node.kind == 'CallExpression':
            self.call(node, position)
            return
        if node.kind == 'SafeMemberExpression':
            self.safe_member(node)
            return
        if node.kind == 'ClassMemberAccess':
            self.read_member(node)
            return
        if node.kind == 'PipeExpression':
            self.pipe_expression(node, position)
            return
        if node.kind == 'UnaryExpression':
            let value = node.children.get(0)
            if value.kind == 'Identifier' and node.token.kind in ['++', '--']:
                self.assign_name(value, node)
            else:
                self.expression(value, 'read')
            return
        if node.kind == 'PerformExpression':
            let last = node.children.len() - 1
            for index in 0..last:
                self.expression(node.children.get(index), 'read')
            let operation = node.children.get(last)
            let name = operation.children.get(0).value
            let text = ''.join(['`perform ', operation.value, '.', name, '`'])
            self.hold_for(node.token, text, self.effect_identity(operation.value), [name])
            return
        if node.kind == 'HandleExpression':
            self.handle_expression(node, position)
            return
        if node.kind in ['ResumeExpression', 'AbortExpression']:
            for child in node.children:
                self.expression(child, 'alias')
            if node.kind == 'ResumeExpression':
                self.hold(node.token, '`resume`')
            return
        if node.kind == 'TryExpression':
            self.expression(node.children.get(0), position)
            if self.result.unsupported is None:
                self.fail(node, 'this `try`')
            return
        if node.kind == 'Parenthesized':
            self.expression(node.children.get(0), position)
            return
        if node.kind == 'MatchExpression':
            let _ = self.match_paths(node, position=position)
            return
        if node.kind in ['TypeAnnotation', 'IntegerLiteral', 'FloatLiteral', 'CharLiteral', 'ByteLiteral',
                         'StringLiteral', 'BooleanLiteral', 'NoneLiteral', 'ComplexLiteral', 'SourceEnd']:
            return
        if node.kind in ['ListLiteral', 'TupleLiteral', 'ArrayLiteral', 'MatrixLiteral', 'MapLiteral', 'MapEntry', 'SetLiteral', 'RecordLiteral']:
            for child in node.children:
                self.expression(child, position == 'part' ? 'part' : 'store')
            return
        if node.kind == 'SpreadExpression':
            # Spreading reads the source container and stores its elements.
            self.expression(node.children.get(0), 'read')
            return
        if node.kind in ['NamedArgument', 'CastExpression', 'JunctionLiteral']:
            for child in node.children:
                self.expression(child, node.kind == 'JunctionLiteral' ? 'alias' : position)
            return
        if node.kind == 'AwaitExpression':
            let previous = self.running
            self.running := node.children.get(0)
            self.expression(node.children.get(0), 'read')
            self.running := previous
            return
        if node.kind == 'TernaryExpression':
            self.ternary_expression(node, position)
            return
        if node.kind == 'AssertStatement':
            for child in node.children:
                self.expression(child, 'read')
            return
        if node.kind == 'ChainedComparisonExpression':
            self.chained_comparison(node)
            return
        if node.kind == 'CoalesceExpression' or node.kind == 'LogicalExpression' and node.token.kind in ['AND', 'OR']:
            let coalesce = node.kind == 'CoalesceExpression'
            let role = coalesce ? position : 'read'
            self.expression(node.children.get(0), role)
            let omitted = coalesce ? 'when the value before `??` is used' : ''.join(['when the `', node.token.value, '` does not need this operand'])
            for index in 1..node.children.len():
                self.maybe(node.children.get(index), role, omitted)
            return
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            self.together(node.children)
            return
        if node.kind == 'CustomNumericLiteral':
            return
        if node.kind == 'ReceiverMember':
            self.expression(node.children.get(0), 'read')
            let selector = node.children.get(1)
            if selector.kind == 'CallExpression':
                self.indirect_member(selector)
            else:
                self.expression(selector, 'read')
            return
        # As in BodyWalker.expression, ordinary expressions only read
        # their children. Moves and control flow have dedicated cases above.
        for child in node.children:
            self.expression(child, 'read')
