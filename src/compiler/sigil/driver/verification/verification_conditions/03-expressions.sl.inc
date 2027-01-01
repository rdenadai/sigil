    # Expressions.

    fn any_value(self, node: Node) -> Result[Term, Gap]:
        let found = try self.expression(node)
        if found is Term:
            return Ok(found)
        return Err(gap_at(node, node_name(node)))

    # A value that the solver knows as one number or truth value.
    fn plain(self, value: Term, node: Node) -> Result[Term, Gap]:
        if value.form != FORM_VALUE:
            return Err(gap_at(node, `a value of type {self.shown(value.kind)} here`))
        return Ok(value)

    fn value_of(self, node: Node) -> Result[Term, Gap]:
        let found = try self.any_value(node)
        return self.plain(found, node)

    fn convert(self, node: Node, kind: string) -> Result[Term, Gap]:
        if node.kind == 'NoneLiteral' and self.program.is_option(self.frame.unit, kind):
            return Ok(self.built(kind, 0, []))
        if node.kind == 'Identifier':
            let cell = self.find_cell(node.value)
            if cell >= 0 and self.cell_value(cell).kind == kind:
                return Ok(self.cell_value(cell))  # A name that is not None is still the Option that was declared.
        let value = try self.any_value(node)
        return self.widened(value, kind, node)

    fn widened(self, value: Term, kind: string, node: Node) -> Result[Term, Gap]:
        if value.kind == kind:
            return Ok(value)
        if self.program.is_option(self.frame.unit, kind):
            return self.optional_value(value, kind, node)
        # A number that is written there has the type of its place.
        let number = self.signed_number(node)
        if number is int64 and width_of(kind) != 0 and value.form == FORM_VALUE and value.kind != 'bool':
            if number >= lowest_of(kind) and number <= highest_of(kind):
                return Ok(constant(number, kind))
        let wider = match value.kind:
            'byte' => kind == 'int32' or kind == 'int64'
            'int8' => kind == 'int32' or kind == 'int64'
            'int32' => kind == 'int64'
            _ => false
        if value.form != FORM_VALUE or not wider:
            return Err(gap_at(node, `a conversion from {self.shown(value.kind)} to {self.shown(kind)}`))
        return Ok(self.script.widen(value, kind))

    fn number_value(self, number: int64, node: Node) -> Result[Term, Gap]:
        let kind = try self.kind_of(node)
        if width_of(kind) == 0 or number < lowest_of(kind) or number > highest_of(kind):
            return Err(gap_at(node, 'a number out of the range of its type'))
        return Ok(constant(number, kind))

    fn expression(self, node: Node) -> Result[Option[Term], Gap]:
        return self.followed(node, AS_EXPRESSION)

    # Follow what may be inside itself any number of times, on a new stack when this one gets full.
    fn followed(self, node: Node, step: int64) -> Result[Option[Term], Gap]:
        self.depth += 1
        let found = self.depth - self.stack_start >= STACK_DEPTH ? self.apart(node, step) : self.take(node, step)
        self.depth -= 1
        return found

    fn take(self, node: Node, step: int64) -> Result[Option[Term], Gap]:
        if step == AS_EXPRESSION:
            return self.dispatch(node)
        if step == AS_STATEMENT:
            try self.run_statement(node)
        else:
            try self.run_branches(node, step)
        return Ok(None)

    # A generator runs on a stack of its own.
    fn on_new_stack(self, node: Node, step: int64) -> Iterator[Result[Option[Term], Gap]]:
        let start = self.stack_start
        self.stack_start := self.depth
        let found = self.take(node, step)
        self.stack_start := start
        yield found

    fn apart(self, node: Node, step: int64) -> Result[Option[Term], Gap]:
        let results: list[Result[Option[Term], Gap]] = []
        let _ = self.collect_apart(node, step, results)
        return results.get(0)

    # A loop over a generator needs a function that can return an `Error`.
    fn collect_apart(self, node: Node, step: int64, results: list[Result[Option[Term], Gap]]) -> Result[None, Error]:
        for found in self.on_new_stack(node, step):
            results.append(found)
        return Ok(None)

    fn dispatch(self, node: Node) -> Result[Option[Term], Gap]:
        self.steps += 1
        if self.steps > MOST_STEPS:
            let around = self.site
            return Err(gap_at(around is Node ? around : node, 'so much code that the proof would be too large'))
        let kind = node.kind
        if kind == 'CallExpression':
            return self.call(node)
        if kind == 'AssertStatement':
            try self.assertion(node)
            return Ok(None)
        if kind == 'MatchExpression':
            return self.matching(node, true)
        if kind == 'MatchStatement':
            return self.matching(node, false)
        if kind == 'ClassMemberAccess' or kind == 'ReceiverMember':
            if node.children.len() > 0:
                return self.member(node)
        let value = try self.simple(node)
        return Ok(value)

    # An expression that always has a value.
    fn simple(self, node: Node) -> Result[Term, Gap]:
        let kind = node.kind
        if kind == 'Parenthesized':
            return self.any_value(node.children.get(0))
        if kind == 'IntegerLiteral' or kind == 'ByteLiteral':
            let number = integer_literal(node.value)
            if number is int64:
                return self.number_value(number, node)
            return Err(gap_at(node, 'a number out of the range of its type'))
        if kind == 'BooleanLiteral':
            return Ok(boolean(node.value == 'true'))
        if kind == 'StringLiteral' and self.annotation(node) != 'char':
            return self.text_literal(node)
        if kind == 'StringTemplate':
            return self.template(node)
        if kind == 'Identifier':
            return self.identifier(node)
        if kind == 'UnaryExpression':
            return self.unary(node)
        if kind == 'BinaryExpression':
            return self.binary(node)
        if kind == 'LogicalExpression' or kind == 'ComparisonExpression':
            return self.logical(node)
        if kind == 'ChainedComparisonExpression':
            let operands = node.children.get(1).children
            let first = try self.value_of(operands.get(0))
            return self.link(node, 0, first)
        if kind == 'TernaryExpression':
            return self.ternary(node)
        if kind == 'CastExpression' and node.children.len() == 1:
            return self.cast_value(node)
        if kind == 'AssignmentExpression':
            return self.assignment(node)
        if kind == 'RecordLiteral':
            return self.record_value(node)
        if kind == 'TupleLiteral':
            return self.tuple_value(node, false)
        if kind == 'ListLiteral' or kind == 'ArrayLiteral':
            return self.list_value(node)
        if kind == 'CoalesceExpression':
            return self.coalesce(node)
        if kind == 'TypeTest':
            return self.type_test(node)
        return Err(gap_at(node, node_name(node)))

    fn identifier(self, node: Node) -> Result[Term, Gap]:
        let cell = self.find_cell(node.value)
        if cell < 0:
            return self.module_value(node, node.value, self.frame.unit)
        let value = self.cell_value(cell)
        let kind = self.annotation(node)
        if kind.starts_with('float'):
            return Err(gap_at(node, `a value of type {kind}`))
        if kind == '' or refinement_storage(kind) == value.kind:
            return Ok(value)
        return self.narrowed(value, node, refinement_storage(kind))

    fn module_value(self, node: Node, name: string, unit: int64) -> Result[Term, Gap]:
        let found = self.program.units.get(unit).constants.get(name)
        if found is ModuleConstant:
            let kind = refinement_storage(found.kind)
            let number = found.number
            if number is int64 and width_of(kind) != 0:
                return Ok(constant(number, kind))
            let text = found.text
            if text is string:
                return Ok(self.known_text(text))
        return Err(gap_at(node, `the variable '{name}' of the module`))

    fn unary(self, node: Node) -> Result[Term, Gap]:
        let operand = node.children.get(0)
        let kind = try self.kind_of(node)
        let operator = node.value.lower()
        if operator == 'not':
            let holds = try self.truth(operand)
            return Ok(value_term('bool', self.script.negated(holds)))
        if operator == '-' and operand.kind == 'IntegerLiteral':
            # The literal alone may not fit, as in the lowest number of a type.
            let number = integer_literal(operand.value)
            if number is int64:
                return self.number_value(-number, node)
            if operand.value == '9223372036854775808':
                return self.number_value(-9223372036854775808, node)
        if not (kind == 'int8' or kind == 'int32' or kind == 'int64') or not (operator == '-' or operator == '~'):
            return Err(gap_at(node, `{operator_text(node.value)} here`))
        let value = try self.value_of(operand)
        if value.kind != kind:
            return Err(gap_at(node, node_name(node)))
        if operator == '~':
            return Ok(self.script.complement(value))
        let computed = self.script.negate(value)
        self.require_checks(computed.checks, node, kind, 'negate')
        return Ok(computed.value)

    fn binary(self, node: Node) -> Result[Term, Gap]:
        let operator = node.value
        if operator not in ['+', '-', '*', '&', '|', '^', '<<', '>>', '//', '%'] or node.children.len() != 2:
            return Err(gap_at(node, operator_text(operator)))
        let kind = try self.kind_of(node)
        let left = try self.value_of(node.children.get(0))
        let right = try self.value_of(node.children.get(1))
        if not (kind == 'int8' or kind == 'int32' or kind == 'int64'):
            return Err(gap_at(node, `{operator_text(operator)} with a result of type {self.shown(kind)}`))
        let most: int64 = left.kind == 'byte' or right.kind == 'byte' ? 32 : 0
        let one = try self.widened(left, kind, node.children.get(0))
        let plain_one = try self.plain(one, node.children.get(0))
        let two = try self.widened(right, kind, node.children.get(1))
        let plain_two = try self.plain(two, node.children.get(1))
        let computed = self.script.binary(operator, plain_one, plain_two, most_shift=most)
        self.require_checks(computed.checks, node, kind, operator)
        return Ok(computed.value)

    fn logical(self, node: Node) -> Result[Term, Gap]:
        let operator = node.value.lower()
        let left_node = node.children.get(0)
        let right_node = node.children.get(1)
        if operator == 'and' or operator == 'or':
            let left = try self.truth(left_node)
            return self.lazily(left, right_node, operator == 'or')
        if operator in ['is', 'is not', '==', '!='] and right_node.kind == 'NoneLiteral':
            let value = try self.any_value(left_node)
            let has_value = 'true'
            if value.kind == 'none' or self.program.is_option(self.frame.unit, value.kind):
                let found = try self.present(value, node)
                has_value := found.condition
            let negative = operator == 'is' or operator == '=='
            return Ok(value_term('bool', negative ? self.script.negated(has_value) : has_value))
        if operator in ['is', 'is not'] and right_node.kind == 'Identifier':
            let value = try self.any_value(left_node)
            if (self.program.is_option(self.frame.unit, value.kind) and
                    self.program.shown(self.frame.unit, self.program.arguments(self.frame.unit, value.kind).get(0)) == right_node.value):
                let found = try self.present(value, node)
                return Ok(value_term('bool', operator == 'is' ? found.condition : self.script.negated(found.condition)))
        if (operator == 'in' or operator == 'not in') and right_node.kind == 'RangeExpression':
            let item = try self.value_of(left_node)
            let within = try self.within_range(item, right_node, node)
            return Ok(value_term('bool', operator == 'in' ? within : self.script.negated(within)))
        let left_value = try self.any_value(left_node)
        let right_value = try self.any_value(right_node)
        if operator == 'in' or operator == 'not in':
            let items = self.contents(right_value, self.cells)
            if items.form != FORM_SEQ:
                return Err(gap_at(node, `{operator_text(operator)} here`))
            let element = refinement_storage(self.program.element_of(self.frame.unit, items.kind))
            let wanted = try self.widened(left_value, element, node)
            let found = try self.contains_item(items, wanted, node)
            return Ok(operator == 'in' ? found : value_term('bool', self.script.negated(found.text)))
        return self.compare_values(operator, left_value, right_value, node)

    fn compare_values(self, operator: string, left: Term, right: Term, node: Node) -> Result[Term, Gap]:
        let ordered = operator != '==' and operator != '!='
        if left.form != FORM_VALUE or right.form != FORM_VALUE:
            if ordered:
                return Err(gap_at(node, `{operator_text(operator)} here`))
            let same = try self.same_values(left, right, node)
            return Ok(value_term('bool', operator == '==' ? same : self.script.negated(same)))
        # An integer is compared with a wider one as that type, which keeps its value.
        let one = left
        let two = right
        let first = width_of(left.kind)
        let second = width_of(right.kind)
        if left.kind != right.kind and left.kind != 'bool' and right.kind != 'bool' and first != 0 and second != 0:
            if first < second:
                one := try self.widened(left, right.kind, node)
            else if second < first:
                two := try self.widened(right, left.kind, node)
        if (operator not in ['==', '!=', '<', '<=', '>', '>='] or one.kind != two.kind or
                ordered and one.kind == 'bool'):
            return Err(gap_at(node, `{operator_text(operator)} here`))
        return Ok(self.script.compare(operator, one, two))

    fn link(self, node: Node, index: int64, left: Term) -> Result[Term, Gap]:
        let operators = node.children.get(0).children
        let operands = node.children.get(1).children
        let right = try self.value_of(operands.get(index + 1))
        let holds = try self.compare_values(operators.get(index).token.kind, left, right, node)
        if index + 1 == operators.len():
            return Ok(holds)
        let made = self.fork(holds.text)
        let found: Option[Term] = None
        if self.path != 'false':
            found := try self.link(node, index + 1, right)
        self.other_way(made)
        let _ = self.join_ways(made)
        return Ok(self.decided(holds.text, found, false))

    fn ternary(self, node: Node) -> Result[Term, Gap]:
        let condition = try self.truth(node.children.get(0))
        let kind = try self.kind_of(node)
        let made = self.fork(condition)
        let first: Option[Term] = None
        let second: Option[Term] = None
        if self.path != 'false':
            first := try self.convert(node.children.get(1), kind)
        self.other_way(made)
        if self.path != 'false':
            second := try self.convert(node.children.get(2), kind)
        let ways = self.join_ways(made, first, second)
        return self.merged(condition, ways.first, ways.second, node)

    fn cast_value(self, node: Node) -> Result[Term, Gap]:
        let kind = try self.kind_of(node)
        if self.program.is_option(self.frame.unit, kind):
            return self.convert(node.children.get(0), kind)
        let value = try self.value_of(node.children.get(0))
        if value.kind == 'bool' and kind != 'bool' or width_of(kind) == 0 and kind != 'bool':
            return Err(gap_at(node, `a conversion from {self.shown(value.kind)} to {self.shown(kind)}`))
        let computed = self.script.cast(value, kind)
        self.require_checks(computed.checks, node)
        return Ok(computed.value)

    fn assignment(self, node: Node) -> Result[Term, Gap]:
        let target = node.children.get(0)
        let source = node.children.get(1)
        let cell = target.kind == 'Identifier' ? self.find_cell(target.value) : -1
        let problem = 'an assignment to something other than a local variable'
        if cell < 0:
            return Err(gap_at(node, problem))
        let operator = node.token.kind
        let old = self.cell_value(cell)
        if operator == '=' or operator == ':=':
            let value = try self.convert(source, old.kind)
            self.cells.set(cell, value)
            return Ok(value)
        let right = try self.value_of(source)
        if right.kind != old.kind and width_of(right.kind) != 0 and width_of(old.kind) != 0:
            right := try self.widened(right, old.kind, source)
        if (old.form != FORM_VALUE or operator not in ['+=', '-=', '*=', '//=', '%='] or right.kind != old.kind or
                old.kind == 'byte'):
            return Err(gap_at(node, `{operator_text(operator)} here`))
        let base = operator.slice(0, operator.len() - 1)
        let computed = self.script.binary(base, old, right)
        self.require_checks(computed.checks, node, old.kind, base)
        self.cells.set(cell, computed.value)
        return Ok(computed.value)

    # Strings: a length, and a number that tells two strings of one length apart.

    fn text_of(self, length: Term, identity: Term) -> Term:
        return sum_term('string', constant(0, 'byte'), [CaseValue(true, [length, identity])])

    fn known_text(self, text: string) -> Term:
        if not self.script.texts.contains(text):
            self.script.texts.set(text, self.script.texts.len())
        let number = self.script.texts.get(text, 0)
        return self.text_of(constant(text.len(), 'int64'), constant(number, 'int64'))

    fn text_literal(self, node: Node) -> Result[Term, Gap]:
        return match decode_source_text(node.value):
            Ok(text) => Ok(self.known_text(text))
            Err(_) => Err(gap_at(node, node_name(node)))

    fn unknown_text(self) -> Term:
        let length = self.script.declare('int64')
        let identity = self.script.declare('int64')
        self.state_fact(self.within(length, constant(MOST_LENGTH + 1, 'int64')))
        let empty = self.script.compare('==', length, constant(0, 'int64')).text
        let first = self.script.compare('==', identity, constant(0, 'int64')).text
        self.state_fact(self.script.either(self.script.negated(empty), first))
        return self.text_of(length, identity)

    fn text_length(self, value: Term) -> Term:
        return value.cases.get(0).parts.get(0)

    # A text with values in it, of which nothing is known. The values are followed, because they can stop.
    fn template(self, node: Node) -> Result[Term, Gap]:
        let written: list[string] = []
        for part in node.children:
            if part.kind != 'TemplateText' and part.kind != 'StringLiteral':
                break
            let decoded = match decode_source_text(part.value):
                Ok(text) => text
                Err(_) => part.value
            written.append(decoded)
        if written.len() == node.children.len():
            return Ok(self.known_text(''.join(written)))
        try self.printed(node)
        return Ok(self.unknown_text())

    # Follow what `print` shows. Text itself cannot stop the program.
    fn printed(self, node: Node) -> Result[None, Gap]:
        if node.kind == 'StringTemplate':
            for part in node.children:
                try self.printed(part)
        else if node.kind != 'StringLiteral' and node.kind != 'TemplateText':
            if not self.program.runs_no_method(self.frame.unit, self.annotation(node)):
                return Err(gap_at(node, 'text that a method of the program can write'))
            let _ = try self.any_value(node)
        return Ok(None)
