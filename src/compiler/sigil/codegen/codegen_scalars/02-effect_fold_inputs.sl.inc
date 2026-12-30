    # A local counter that is initialized to zero, tested once per iteration
    # and incremented exactly once can use the range fold's cursor. Neither
    # the suspended expression nor the accumulator may inspect the counter.
    fn counted_effect_fold(self, statements: list[Node]) -> list[Node]:
        if statements.len() != 4 or statements.get(2).kind != 'LoopStatement':
            return statements
        let counter = statements.get(0)
        let initial = statements.get(1)
        let iteration = statements.get(2)
        let returned = statements.get(3)
        if (counter.kind != 'VariableDeclaration' or counter.children.len() == 0 or self.node_kind(counter) != 'int32' or
            initial.kind != 'VariableDeclaration' or initial.value == counter.value or
            self.references_loop_index([initial, returned], counter.value) or iteration.children.len() != 2):
            return statements
        let zero = counter.children.get(counter.children.len() - 1)
        let condition = iteration.children.get(0)
        let block = iteration.children.get(1)
        if (zero.kind != 'IntegerLiteral' or zero.value != '0' or condition.kind != 'Condition' or
            condition.children.len() > 1 or block.kind != 'Block' or block.children.len() < 2):
            return statements
        let body: list[Node] = [...block.children]
        let comparison = '<'
        let test = condition
        if condition.children.len() == 1:
            test := condition.children.get(0)
        else:
            let last = body.get(body.len() - 1)
            if last.kind != 'ConditionalStatement' or last.children.len() != 2:
                return statements
            let positive = last.children.get(0)
            let negative = last.children.get(1)
            if (positive.kind != 'IfStatement' or positive.children.len() != 2 or positive.children.get(1).children.len() != 1 or
                positive.children.get(1).children.get(0).kind != 'BreakStatement' or negative.kind != 'ElseStatement' or
                negative.children.len() != 1 or negative.children.get(0).kind != 'ContinueStatement'):
                return statements
            comparison := '>='
            test := positive.children.get(0)
            let _ = body.pop()
        if (test.kind != 'LogicalExpression' or test.token.value != comparison or test.children.len() != 2 or
            test.children.get(0).kind != 'Identifier' or test.children.get(0).value != counter.value):
            return statements
        let limit = test.children.get(1)
        if (limit.kind != 'IntegerLiteral' or not self.positive_loop_count(limit.value) or int64(limit.value) > 2147483647):
            return statements
        let increment = body.get(body.len() - 1)
        if (increment.kind != 'AssignmentExpression' or increment.token.value != ':=' or
            increment.children.get(0).kind != 'Identifier' or increment.children.get(0).value != counter.value):
            return statements
        let value = increment.children.get(1)
        if (value.kind != 'BinaryExpression' or value.token.value != '+' or value.children.get(0).kind != 'Identifier' or
            value.children.get(0).value != counter.value or value.children.get(1).kind != 'IntegerLiteral' or
            value.children.get(1).value != '1'):
            return statements
        let _ = body.pop()
        if self.references_loop_index(body, counter.value):
            return statements
        let domain = Node('RangeExpression', '..', iteration.token, [zero, limit])
        let index = Node('IdentifierPattern', counter.value, counter.token, [])
        let bindings = Node('ForBindings', '', iteration.token, [index])
        let steps = Node(block.kind, block.value, block.token, body)
        let loop_node = Node('ForStatement', '', iteration.token, [bindings, domain, steps])
        return [initial, loop_node, returned]

    # Immutable strings need no frame slot. Substitute only reads in the
    # accumulator update, and only when the operation and loop header never
    # mention the binding. Leave general managed temporaries in their scope.
    fn fold_string_input(self, statements: list[Node]) -> list[Node]:
        if statements.len() not in [3, 4]:
            return statements
        let offset = statements.len() - 3
        let initial = statements.get(offset)
        let iteration = statements.get(offset + 1)
        let returned = statements.get(offset + 2)
        if iteration.kind != 'ForStatement' or iteration.children.get(1).kind != 'RangeExpression':
            return statements
        let block = iteration.children.get(2)
        if block.children.len() + offset != 3:
            return statements
        let binding = offset == 1 ? statements.get(0) : block.children.get(0)
        let item = block.children.get(1 - offset)
        let update = block.children.get(2 - offset)
        if (binding.kind not in ['VariableDeclaration', 'ConstantDeclaration'] or binding.children.len() == 0 or
            self.node_kind(binding) != 'string' or item.kind != 'VariableDeclaration' or
            update.kind != 'AssignmentExpression' or update.token.value != ':=' or
            self.references_loop_index([initial, iteration.children.get(0), iteration.children.get(1), item, returned,
                                        update.children.get(0)], binding.value)):
            return statements
        let string_value = binding.children.get(binding.children.len() - 1)
        if string_value.kind != 'StringLiteral' or not self.suspension_input_call(update.children.get(1)):
            return statements
        let expression = self.fold_string_reads(update.children.get(1), binding.value, string_value)
        if expression is not Node:
            return statements
        let replaced = Node(update.kind, update.value, update.token, [update.children.get(0), expression])
        let steps = Node(block.kind, block.value, block.token, [item, replaced])
        let inputs = [iteration.children.get(0), iteration.children.get(1), steps]
        return [initial, Node(iteration.kind, iteration.value, iteration.token, inputs), returned]

    fn fold_string_reads(self, node: Node, name: string, string_value: Node) -> Option[Node]:
        if node.kind == 'Identifier':
            return node.value == name ? string_value : node
        if node.kind not in ['CallExpression', 'BinaryExpression', 'CastExpression', 'IntegerLiteral', 'Parenthesized'] or node.value == name:
            return None
        let parts: list[Node] = []
        for part in node.children:
            let substituted = self.fold_string_reads(part, name, string_value)
            if substituted is not Node:
                return None
            parts.append(substituted)
        return Node(node.kind, node.value, node.token, parts)

    # Adjacent literal ranges with no intervening work share one cursor
    # when both indices are unobservable. Restrict the product to int32 so
    # checked arithmetic in the compiler never overflows.
    fn flatten_range_folds(self, statements: list[Node]) -> list[Node]:
        if statements.len() != 3 or statements.get(1).kind != 'ForStatement':
            return statements
        let iteration = statements.get(1)
        let domain = iteration.children.get(1)
        let total: int64 = 1
        let depth: int64 = 0
        loop:
            let range_input = iteration.children.get(1)
            let bindings = iteration.children.get(0).children
            let body = iteration.children.get(2)
            if (bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern' or
                range_input.kind != 'RangeExpression' or range_input.value != '..' or range_input.children.len() != 2 or
                self.references_loop_index(body.children, bindings.get(0).value)):
                return statements
            let first = range_input.children.get(0)
            let last = range_input.children.get(1)
            if (first.kind != 'IntegerLiteral' or first.value != '0' or last.kind != 'IntegerLiteral' or
                not self.positive_loop_count(last.value) or int64(last.value) > 2147483647):
                return statements
            total *= int64(last.value)
            if total > 2147483647:
                return statements
            depth += 1
            if body.children.len() != 1 or body.children.get(0).kind != 'ForStatement':
                if depth == 1:
                    return statements
                let limit = Node('IntegerLiteral', `{total}`, last.token, [])
                let range_node = Node(domain.kind, domain.value, domain.token, [first, limit])
                let loop_node = Node(iteration.kind, iteration.value, iteration.token, [iteration.children.get(0), range_node, body])
                return [statements.get(0), loop_node, statements.get(2)]
            iteration := body.children.get(0)

    # A runtime bound determines the initial countdown, including descending
    # ranges. An empty range bypasses the handler altogether, so the original
    # call still evaluates its entry contract, initial value and cleanup.
    fn runtime_fold_limit(self, node: Node, clause: Node, kind: string, routine: Signature, operation: Signature,
                          operation_key: string, statements: list[Node], cleanup: list[Node], bounds: Node) -> Result[Operand, CodegenError]:
        let subject = node.children.get(0)
        let bound = bounds.children.get(1)
        if (bounds.children.get(0).value != '0' or routine.parameter_types.len() != 1 or
            routine.parameter_types.get(0) != 'int32' or routine.parameter_index(bound.value) != 0 or
            statements.get(0).value == bound.value or subject.children.len() != 1):
            return Err(unsupported(bound))
        let argument = subject.children.get(0)
        if argument.kind not in ['Identifier', 'IntegerLiteral'] or self.node_kind(argument) != 'int32':
            return Err(unsupported(argument))
        let count = try self.expression(argument)
        let wide = self.output(`sext i32 {count.value} to i64`)
        let negative = self.output(`icmp slt i64 {wide}, 0`)
        let reversed = self.output(`sub i64 0, {wide}`)
        let limit = self.output(`select i1 {negative}, i64 {reversed}, i64 {wide}`)
        let empty = self.output(`icmp eq i64 {limit}, 0`)
        let ty = self.layouts.payload_type(kind)
        let slot = self.entry_slot(ty)
        let id = self.next_label()
        self.lines.append(`    br i1 {empty}, label %fold_empty{id}, label %fold_values{id}`)
        self.lines.append(`fold_empty{id}:`)
        let previous = self.effect_signal
        if previous == 'null':
            self.effect_signal := self.entry_slot('ptr')
            self.lines.append(`    store ptr null, ptr {self.effect_signal}`)
        let initial = try self.expression(subject)
        self.effect_signal := previous
        self.lines.append(`    store {ty} {initial.value}, ptr {slot}`)
        self.lines.append(`    br label %fold_join{id}`)
        self.lines.append(`fold_values{id}:`)
        let result = try self.handle_fold_stage(node, clause, kind, routine, operation, operation_key, statements,
                                                cleanup, dynamic_limit=limit)
        self.lines.append(`    store {ty} {result.value}, ptr {slot}`)
        self.lines.append(`    br label %fold_join{id}`)
        self.lines.append(`fold_join{id}:`)
        return Ok(Operand { kind: kind, value: self.output(`load {ty}, ptr {slot}`) })
