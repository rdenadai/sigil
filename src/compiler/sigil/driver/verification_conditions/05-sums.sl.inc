    # Values with cases, `Option`, `Result`, enums, records and tuples. Such a
    # value is a tag and the fields of each case. A case that the value can
    # never be has no fields.

    # A value of which only the type is known, and the facts that its type gives.
    fn unknown(self, kind: string, depth: int64 = 0, lists: int64 = SHARED) -> Result[Term, Gap]:
        let unit = self.frame.unit
        let wide = refinement_storage(kind)
        if wide == 'none':
            return Ok(hidden_term('none', 'none'))
        let value = hidden_term(wide, 'none')
        if self.program.is_product(unit, wide):
            let tag = constant(0, 'byte')
            let fields = try self.case_fields(wide, tag, 0, depth, FROZEN)
            value := sum_term(wide, tag, [CaseValue(true, fields)])
            try self.assume_invariant(wide, value)
        else if self.program.is_sum(unit, wide) and depth < MOST_DEPTH:
            let known = self.program.cases(unit, wide)
            if known.len() > 255:
                return Err(Gap('an enum with that many variants'))
            let tag = self.script.declare('byte')
            self.assume(self.script.compare('<', tag, constant(known.len(), 'byte')).text)
            let cases: list[CaseValue] = []
            for index in 0..known.len():
                let fields = try self.case_fields(wide, tag, index, depth + 1, lists)
                cases.append(CaseValue(true, fields))
            value := sum_term(wide, tag, cases)
        else if wide == 'bool' or width_of(wide) != 0:
            value := self.script.declare(wide)
        else if self.program.is_list(unit, wide):
            let made = try self.unknown_list(wide, lists)
            value := made
        else if wide == 'string':
            value := self.unknown_text()
        else:
            return Ok(self.script.hide(wide))
        try self.assume_refinement(kind, value)
        return Ok(value)

    # Unknown fields of one case. What their types say of them holds only in that case.
    fn case_fields(self, kind: string, tag: Term, index: int64, depth: int64, lists: int64) -> Result[list[Term], Gap]:
        let path = self.path
        self.path := self.script.both(path, self.is_case(tag, index))
        let inner = self.program.enumeration(self.frame.unit, kind) is not None ? FROZEN : lists
        let fields: list[Term] = []
        for part in self.program.cases(self.frame.unit, kind).get(index).kinds:
            let value = try self.unknown(part, depth, inner)
            fields.append(value)
        self.path := path
        return Ok(fields)

    # What the `invariant` of a record says of every value of it.
    fn assume_invariant(self, kind: string, value: Term) -> Result[None, Gap]:
        let layout = self.program.record(self.frame.unit, kind)
        if layout is not RecordLayout or layout.invariants.len() == 0:
            return Ok(None)
        if layout.generics.names.len() != 0:
            return Err(Gap(`the invariant of {self.shown(kind)}`))
        let frame = self.frame
        let trusting = self.trusting
        let unrun = self.unrun
        if self.program.type_recurs(frame.unit, kind):
            let first = layout.invariants.get(0)
            return Err(gap_at(first, `'{layout.source_name}' in a condition, which may not end`))
        self.trusting := true
        self.unrun := false
        self.field_frame(layout, value.cases.get(0).parts)
        for clause in layout.invariants:
            let holds = try self.clause_truth(clause.children.get(0))
            self.assume(holds)
        self.trusting := trusting
        self.unrun := unrun
        self.frame := frame
        return Ok(None)

    fn field_frame(self, layout: RecordLayout, parts: list[Term]) -> None:
        self.frame := Frame(self.program.declaring(self.frame.unit, layout.source_name), 'none')
        for index in 0..parts.len():
            self.declare_name(layout.fields.get(index).name, parts.get(index))

    fn assume_refinement(self, kind: string, value: Term) -> Result[None, Gap]:
        if not kind.starts_with('.refined.'):
            return Ok(None)
        let is_text = refinement_storage(kind) == 'string'
        let path = self.path
        let frame = self.frame
        let trusting = self.trusting
        let unrun = self.unrun
        let done = match self.assume_checks(kind, value):
            Ok(_) => None
            Err(problem) => problem
        self.trusting := trusting
        self.unrun := unrun
        self.frame := frame
        if done is Gap and not is_text:
            return Err(done)
        self.path := path
        return Ok(None)

    fn assume_checks(self, kind: string, value: Term) -> Result[None, Gap]:
        self.trusting := true
        self.unrun := false
        let frame = self.frame
        for layout in self.program.refinements(frame.unit, kind):
            let name = `refinement {layout.canonical}`
            if self.open.contains(name):
                return Err(Gap(`the condition of {layout.source_name}`))
            let unit = self.program.declaring(frame.unit, layout.node.value)
            self.open.append(name)
            self.frame := Frame(unit, 'none')
            self.declare_name('value', value)
            for part in conjuncts(layout.node.children.get(1).children.get(0)):
                if refinement_storage(kind) == 'string':
                    let path = self.path
                    let done = match self.clause_truth(part):
                        Ok(holds) => holds
                        Err(_) => None
                    if done is string:
                        self.assume(done)
                    else:
                        self.path := path
                else:
                    let holds = try self.clause_truth(part)
                    self.assume(holds)
            let _ = self.open.pop()
            self.frame := frame
        return Ok(None)

    fn is_case(self, tag: Term, index: int64) -> string:
        if tag.text.starts_with('(_ bv'):
            return tag.text == constant(index, 'byte').text ? 'true' : 'false'
        return self.script.compare('==', tag, constant(index, 'byte')).text

    fn built(self, kind: string, index: int64, fields: list[Term]) -> Term:
        let count = self.program.cases(self.frame.unit, kind).len()
        let cases: list[CaseValue] = []
        for place in 0..count:
            if place == index:
                cases.append(CaseValue(true, fields))
            else:
                cases.append(CaseValue(false, []))
        return sum_term(kind, constant(index, 'byte'), cases)

    # `Ok(...)` or `Err(...)`.
    fn outcome(self, node: Node) -> Result[Term, Gap]:
        let kind = try self.kind_of(node)
        if not self.program.is_result(self.frame.unit, kind) or node.children.len() != 1:
            return Err(gap_at(node, `the call of '{node.value}'`))
        let index: int64 = node.value == 'Ok' ? 0 : 1
        let payload = try self.part(node.children.get(0), self.program.arguments(self.frame.unit, kind).get(index))
        return Ok(self.built(kind, index, [payload]))

    # A value in a place that may be empty.
    fn optional_value(self, value: Term, kind: string, node: Node) -> Result[Term, Gap]:
        let inner = try self.modelled(self.program.arguments(self.frame.unit, kind).get(0), node)
        let wide = try self.widened(value, inner, node)
        return Ok(self.built(kind, 1, [wide]))

    # Whether an `Option` has a value, and that value.
    fn present(self, value: Term, node: Node) -> Result[Matched, Gap]:
        if value.form != FORM_SUM or not self.program.is_option(self.frame.unit, value.kind):
            return Err(gap_at(node, node_name(node)))
        let entry = value.cases.get(1)
        let fields = entry.parts
        if not entry.present:
            fields := try self.case_fields(value.kind, tag_of(value), 1, 0, SHARED)
        return Ok(Matched(self.is_case(tag_of(value), 1), [NamedTerm('', fields.get(0))]))

    # The value of an `Option` where the program already knows that there is one.
    fn narrowed(self, value: Term, node: Node, kind: string) -> Result[Term, Gap]:
        let found = try self.present(value, node)
        let inner = found.names.get(0).value
        if inner.kind != kind:
            return Err(gap_at(node, node_name(node)))
        self.oblige(found.condition, 'this value is not None', node)
        return Ok(inner)

    fn coalesce(self, node: Node) -> Result[Term, Gap]:
        let subject = try self.any_value(node.children.get(0))
        let found = try self.present(subject, node)
        let inner = found.names.get(0).value
        let kind = try self.kind_of(node)
        let made = self.fork(found.condition)
        let first: Option[Term] = None
        let second: Option[Term] = None
        if self.path != 'false':
            first := try self.widened(inner, kind, node)
        self.other_way(made)
        if self.path != 'false':
            second := try self.convert(node.children.get(1), kind)
        let ways = self.join_ways(made, first, second)
        return self.merged(found.condition, ways.first, ways.second, node)

    # The value of a branch. A way that is never taken has none.
    fn merged(self, condition: string, first: Option[Term], second: Option[Term], node: Node) -> Result[Term, Gap]:
        if first is Term:
            let other = second is Term ? second : first
            return Ok(self.choose_values(condition, first, other, self.cells, self.cells))
        if second is Term:
            return Ok(second)
        return Err(gap_at(node, node_name(node)))

    # `value is int32` on an `Option[int32]`.
    fn type_test(self, node: Node) -> Result[Term, Gap]:
        let value = try self.any_value(node.children.get(0))
        let found = try self.present(value, node)
        if node.value != 'is':
            return Err(gap_at(node, 'a test of a type'))
        return Ok(value_term('bool', found.condition))

    # Whether two values are equal: the same case, with the same fields.
    fn same_values(self, left: Term, right: Term, node: Node) -> Result[string, Gap]:
        let one = left
        let two = right
        let unit = self.frame.unit
        if one.kind != two.kind:
            let flipped = not self.program.is_option(unit, one.kind)
            let optional = flipped ? two : one
            let held = flipped ? one : two
            if not self.program.is_option(unit, optional.kind) or self.program.is_option(unit, held.kind):
                return Err(gap_at(node, 'a comparison of different types'))
            one := optional
            two := try self.widened(held, optional.kind, node)
        if one.form == FORM_VALUE and two.form == FORM_VALUE:
            return Ok(self.script.compare('==', one, two).text)
        if (one.form == FORM_REF or one.form == FORM_SEQ) and (two.form == FORM_REF or two.form == FORM_SEQ):
            return self.same_lists(self.contents(one, self.cells), self.contents(two, self.cells), node)
        if one.form != FORM_SUM or two.form != FORM_SUM:
            if one.kind == 'none':
                return Ok('true')
            return Err(gap_at(node, `a comparison of values that hold a {self.shown(one.kind)}`))
        let result = 'true'
        if not same_term(tag_of(one), tag_of(two)):
            result := self.script.compare('==', tag_of(one), tag_of(two)).text
        for index in 0..one.cases.len():
            let here = self.is_case(tag_of(one), index)
            let first = one.cases.get(index)
            let second = two.cases.get(index)
            if not first.present or not second.present:
                continue
            for place in 0..first.parts.len():
                let same = try self.same_values(first.parts.get(place), second.parts.get(place), node)
                result := self.script.both(result, self.script.either(self.script.negated(here), same))
        return Ok(result)

    # Matching.

    fn matching(self, node: Node, has_value: bool) -> Result[Option[Term], Gap]:
        let subject = try self.unpacked(node.children.get(0))
        let kind = ''
        if has_value:
            let annotated = self.annotation(node)
            if annotated != 'none':
                kind := try self.kind_of(node)
        return self.match_arm(node, 1, subject, kind)

    fn match_arm(self, node: Node, index: int64, subject: Term, kind: string) -> Result[Option[Term], Gap]:
        if index >= node.children.len():
            return Err(gap_at(node, node_name(node)))
        let arm = node.children.get(index)
        let pattern = arm.children.get(0)
        let body = arm.children.get(arm.children.len() - 1)
        let found = try self.pattern_match(pattern, subject)
        let names: list[NamedTerm] = []
        for entry in found.names:
            names.append(NamedTerm(entry.name, self.named_value(entry.value)))
        let condition = found.condition
        if arm.children.len() == 3:
            let matched = condition
            let made = self.fork(matched)
            let guarded: Option[Term] = None
            if self.path != 'false':
                self.push_names(names)
                guarded := try self.condition_term(arm.children.get(1))
                self.pop_scope()
            self.other_way(made)
            let _ = self.join_ways(made)
            condition := self.decided(matched, guarded, false).text
        if index + 1 == node.children.len():
            self.oblige(condition, 'this match covers every value', node)
            return self.arm_body(body, names, kind)
        let made = self.fork(condition)
        let first: Option[Term] = None
        let second: Option[Term] = None
        if self.path != 'false':
            first := try self.arm_body(body, names, kind)
        self.other_way(made)
        if self.path != 'false':
            second := try self.match_arm(node, index + 1, subject, kind)
        let ways = self.join_ways(made, first, second)
        if kind == '':
            return Ok(None)
        let value = try self.merged(condition, ways.first, ways.second, node)
        return Ok(value)

    fn push_names(self, names: list[NamedTerm]) -> None:
        self.push_scope()
        for entry in names:
            self.declare_name(entry.name, entry.value)

    fn arm_body(self, body: Node, names: list[NamedTerm], kind: string) -> Result[Option[Term], Gap]:
        self.push_names(names)
        let result: Option[Term] = None
        if body.kind == 'Block':
            try self.statements(body.children)
        else if kind != '':
            result := try self.convert(body, kind)
        else if body.kind in ['ReturnStatement', 'AssignmentExpression', 'BreakStatement', 'ContinueStatement', 'PassStatement']:
            try self.statement(body)
        else:
            result := try self.expression(body)
        self.pop_scope()
        return Ok(result)

    fn binds(self, name: string, value: Term) -> Matched:
        return Matched('true', [NamedTerm(name, value)])

    fn signed_number(self, node: Node) -> Option[int64]:
        if node.kind == 'IntegerLiteral':
            return integer_literal(node.value)
        if node.kind == 'UnaryExpression' and node.value == '-' and node.children.get(0).kind == 'IntegerLiteral':
            let found = integer_literal(node.children.get(0).value)
            if found is int64:
                return -found
        return None

    # The condition under which a pattern matches, and the values that it names then.
    fn pattern_match(self, pattern: Node, value: Term) -> Result[Matched, Gap]:
        let kind = pattern.kind
        let unit = self.frame.unit
        let problem = 'this pattern'
        if kind == 'NoneLiteral':
            let found = try self.present(value, pattern)
            return Ok(Matched(self.script.negated(found.condition), []))
        if kind == 'StructPattern' or kind == 'BareStructPattern':
            return self.variant_pattern(pattern, value)
        if kind == 'TypePattern' and value.form == FORM_SUM and self.program.is_option(unit, value.kind):
            let found = try self.present(value, pattern)
            let inner = found.names.get(0).value
            if pattern.children.len() == 0:
                return Ok(Matched(found.condition, []))
            let matched = try self.pattern_match(pattern.children.get(0), inner)
            return Ok(Matched(self.script.both(found.condition, matched.condition), matched.names))
        if kind == 'TuplePattern':
            return self.tuple_pattern(pattern, value)
        # A variant without fields can be written as its name alone.
        if kind == 'IdentifierPattern' and value.form == FORM_SUM:
            if self.program.enumeration(unit, value.kind) is not None:
                let cases = self.program.cases(unit, value.kind)
                for index in 0..cases.len():
                    if cases.get(index).name == pattern.value:
                        return self.case_pattern(value, index, [], [], pattern)
        if kind == 'WildcardPattern':
            return Ok(Matched('true', []))
        if kind == 'IdentifierPattern' or kind == 'ShorthandPattern':
            return Ok(self.binds(pattern.value, value))
        if kind == 'BindingPattern':
            let matched = try self.pattern_match(pattern.children.get(0), value)
            matched.names.append(NamedTerm(pattern.value, value))
            return Ok(matched)
        if kind == 'OrPattern':
            let found = try self.pattern_match(pattern.children.get(0), value)
            for index in 1..pattern.children.len():
                let other = try self.pattern_match(pattern.children.get(index), value)
                let names: list[NamedTerm] = []
                for entry in found.names:
                    for second in other.names:
                        if second.name == entry.name:
                            let chosen = self.choose_values(found.condition, entry.value, second.value, self.cells, self.cells)
                            names.append(NamedTerm(entry.name, chosen))
                found := Matched(self.script.either(found.condition, other.condition), names)
            return Ok(found)
        if kind == 'ResultPattern' and value.form == FORM_SUM and self.program.is_result(unit, value.kind):
            return self.case_pattern(value, pattern.value == 'Ok' ? 0 : 1, [0], [pattern.children.get(0)], pattern)
        if (kind == 'RangePattern' and value.form == FORM_VALUE and
                (value.kind == 'int8' or value.kind == 'int32' or value.kind == 'int64')):
            let first = self.signed_number(pattern.children.get(0))
            let last = self.signed_number(pattern.children.get(1))
            if first is not int64 or last is not int64:
                return Err(gap_at(pattern, 'this range'))
            let operator = pattern.value == '..=' ? '<=' : '<'
            let above = self.script.compare('<=', constant(first, value.kind), value).text
            let below = self.script.compare(operator, value, constant(last, value.kind)).text
            return Ok(Matched(self.script.both(above, below), []))
        if kind == 'StringLiteral':
            let known = try self.text_literal(pattern)
            let same = try self.same_values(value, known, pattern)
            return Ok(Matched(same, []))
        if kind in ['IntegerLiteral', 'BooleanLiteral', 'ByteLiteral', 'UnaryExpression']:
            let known = try self.value_of(pattern)
            let same = try self.same_values(value, known, pattern)
            return Ok(Matched(same, []))
        return Err(gap_at(pattern, problem))

    fn variant_pattern(self, pattern: Node, value: Term) -> Result[Matched, Gap]:
        let unit = self.frame.unit
        let is_enum = self.program.enumeration(unit, value.kind) is not None
        if value.form != FORM_SUM or not is_enum and self.program.record(unit, value.kind) is None:
            return Err(gap_at(pattern, 'this pattern'))
        let name = is_enum ? pattern.value.split('.').pop() ?? pattern.value : ''
        let cases = self.program.cases(unit, value.kind)
        let index: int64 = -1
        for place in 0..cases.len():
            if cases.get(place).name == name:
                index := place
        if index < 0:
            return Err(gap_at(pattern, 'this pattern'))
        let fields = cases.get(index).names
        let positions: list[int64] = []
        let inner: list[Node] = []
        for child in pattern.children:
            if child.kind == 'RestPattern':
                if child.value != '_' and child.value != '':
                    return Err(gap_at(child, 'the rest of a record'))
                continue
            let place: int64 = -1
            for at in 0..fields.len():
                if fields.get(at) == child.value:
                    place := at
            if place < 0:
                return Err(gap_at(pattern, 'this pattern'))
            positions.append(place)
            inner.append(child.children.len() == 0 ? child : child.children.get(0))
        return self.case_pattern(value, index, positions, inner, pattern)

    fn case_pattern(self, value: Term, index: int64, positions: list[int64], inner: list[Node],
                    node: Node) -> Result[Matched, Gap]:
        let condition = self.is_case(tag_of(value), index)
        # A case that the value can never be has no fields, but the names in its pattern still need values.
        let entry = value.cases.get(index)
        let fields = entry.parts
        if not entry.present:
            fields := try self.case_fields(value.kind, tag_of(value), index, 0, SHARED)
        let names: list[NamedTerm] = []
        for place in 0..positions.len():
            let matched = try self.pattern_match(inner.get(place), fields.get(positions.get(place)))
            condition := self.script.both(condition, matched.condition)
            for found in matched.names:
                names.append(found)
        return Ok(Matched(condition, names))

    fn tuple_pattern(self, pattern: Node, value: Term) -> Result[Matched, Gap]:
        if value.form != FORM_SUM or not self.program.is_tuple(self.frame.unit, value.kind):
            return Err(gap_at(pattern, 'this pattern'))
        let fields = value.cases.get(0).parts
        let count = pattern.children.len()
        let rest: Option[Node] = None
        if count != 0 and pattern.children.get(count - 1).kind == 'RestPattern':
            rest := pattern.children.get(count - 1)
            count -= 1
        let positions: list[int64] = []
        let inner: list[Node] = []
        for index in 0..count:
            positions.append(index)
            inner.append(pattern.children.get(index))
        let matched = try self.case_pattern(value, 0, positions, inner, pattern)
        if rest is Node and rest.value != '_':
            let kinds = self.program.arguments(self.frame.unit, value.kind)
            let others: list[Term] = []
            let written: list[string] = []
            for index in count..fields.len():
                others.append(fields.get(index))
                written.append(kinds.get(index))
            let kind = `tuple[{', '.join(written)}]`
            matched.names.append(NamedTerm(rest.value, sum_term(kind, constant(0, 'byte'), [CaseValue(true, others)])))
        return Ok(matched)

    # What goes into a field or a list.
    fn part(self, node: Node, kind: string) -> Result[Term, Gap]:
        if kind == 'none' and node.kind == 'NoneLiteral':
            return Ok(hidden_term('none', 'none'))
        let wide = try self.modelled(kind, node)
        return self.convert(node, wide)

    # `Point { x: 1, ...other }` or `Shape.Rect { width: 1 }`.
    fn record_value(self, node: Node) -> Result[Term, Gap]:
        let kind = try self.kind_of(node)
        let unit = self.frame.unit
        let is_enum = self.program.enumeration(unit, kind) is not None
        if not is_enum and not self.program.is_product(unit, kind):
            return Err(gap_at(node, node_name(node)))
        let variant = is_enum ? node.value.split('.').pop() ?? node.value : ''
        let cases = self.program.cases(unit, kind)
        let index: int64 = -1
        for place in 0..cases.len():
            if cases.get(place).name == variant:
                index := place
        if index < 0:
            return Err(gap_at(node, node_name(node)))
        let shape = cases.get(index)
        let given: map[string, Term] = {}
        for child in node.children:  # In the order of the source, as the program does.
            if child.kind == 'SpreadExpression':
                let spread = try self.any_value(child.children.get(0))
                if spread.kind != kind or is_enum:
                    return Err(gap_at(child, 'a spread of another type'))
                for place in 0..shape.names.len():
                    given.set(shape.names.get(place), spread.cases.get(0).parts.get(place))
                continue
            let place: int64 = -1
            for at in 0..shape.names.len():
                if shape.names.get(at) == child.value:
                    place := at
            if place < 0:
                return Err(gap_at(child, node_name(node)))
            let value = try self.part(child.children.get(0), shape.kinds.get(place))
            given.set(child.value, self.contents(value, self.cells))
        let fields: list[Term] = []
        for place in 0..shape.names.len():
            let name = shape.names.get(place)
            let value = given.get(name)
            if value is Term:
                fields.append(value)
            else:
                let made = try self.field_default(node, kind, variant, name, shape.kinds.get(place))
                fields.append(made)
        try self.run_condition(node, node.value)
        let checked = self.check_invariant(node, kind, fields)
        let failed: Option[Gap] = match checked:
            Ok(_) => None
            Err(problem) => problem
        if failed is Gap:
            if self.site is not None or failed.site == node_site(node) or failed.no_fact:
                return Err(failed)
            let name = node.value
            return Err(gap_at(node, failed.reason.contains(name) ? failed.reason : `{failed.reason}, in '{name}'`))
        return Ok(self.built(kind, index, fields))

    # A literal of a record with an `invariant` has to keep it.
    fn check_invariant(self, node: Node, kind: string, fields: list[Term]) -> Result[None, Gap]:
        let layout = self.program.record(self.frame.unit, kind)
        if layout is not RecordLayout or layout.invariants.len() == 0:
            return Ok(None)
        if layout.generics.names.len() != 0:
            return Err(gap_at(node, `the invariant of {self.shown(kind)}`))
        let frame = self.frame
        let tested = false
        for clause in layout.invariants:
            let condition = clause.children.get(0)
            tested := tested or condition.kind != 'BooleanLiteral' or condition.value != 'true'
        let direct = tested and self.is_own_check() and not self.unrun
        let site = arithmetic_proof_site(node.token, 'record', 'invariant')
        let watched = self.watch(direct, site, 'check', layout.invariants)
        self.foreign += 1
        let recurs = self.program.type_recurs(frame.unit, kind)
        for clause in layout.invariants:
            self.field_frame(layout, fields)
            let outer = self.enter_check(node, layout.source_name)
            let found = recurs ? self.check_result(node, layout.source_name, self.built(kind, 0, fields)) : self.clause_truth(clause.children.get(0))
            self.leave_check(outer)
            let holds = try found
            let text = self.clause_text(clause)
            self.frame := frame
            let tick = '`'
            self.oblige(holds, `{tick}{text}{tick}`, outer ?? node, clause_message(clause))
        self.foreign -= 1
        self.unwatch(watched)
        return Ok(None)

    # The value of a field that a literal leaves out: a number, a truth value, a string or `None`.
    fn field_default(self, node: Node, kind: string, variant: string, name: string, part: string) -> Result[Term, Gap]:
        let unit = self.frame.unit
        let layout = self.program.record(unit, kind)
        let enumeration = self.program.enumeration(unit, kind)
        if enumeration is EnumLayout:
            for full in enumeration.variants:
                if full.split('.').pop() == variant:
                    layout := self.program.units.get(unit).records.get(enumeration.records.get(full, ''))
        let problem = `the default of the field '{name}'`
        if layout is not RecordLayout:
            return Err(gap_at(node, problem))
        let found = layout.defaults.get(name)
        if found is not Node:
            return Err(gap_at(node, problem))
        let plain = refinement_storage(part)
        if found.kind == 'NoneLiteral' and self.program.is_option(unit, plain):
            return Ok(self.built(plain, 0, []))
        if found.kind == 'BooleanLiteral' and plain == 'bool':
            return Ok(boolean(found.value == 'true'))
        if found.kind == 'StringLiteral' and plain == 'string':
            return self.text_literal(found)
        let number = self.signed_number(found)
        if number is int64 and width_of(plain) != 0 and number >= lowest_of(plain) and number <= highest_of(plain):
            return Ok(constant(number, plain))
        return Err(gap_at(node, problem))

    # What a pattern takes apart. The program never makes a tuple that is written there, which would copy lists.
    fn unpacked(self, node: Node) -> Result[Term, Gap]:
        if node.kind != 'TupleLiteral':
            return self.any_value(node)
        return self.tuple_value(node, true)

    # The values that a pattern names. A tuple among them is one that the program makes.
    fn named_value(self, value: Term) -> Term:
        if value.form == FORM_SUM and self.program.is_tuple(self.frame.unit, value.kind):
            return self.contents(value, self.cells)
        return value

    fn tuple_value(self, node: Node, shares: bool) -> Result[Term, Gap]:
        let kind = try self.kind_of(node)
        if not self.program.is_tuple(self.frame.unit, kind):
            return Err(gap_at(node, node_name(node)))
        let kinds = self.program.arguments(self.frame.unit, kind)
        if kinds.len() != node.children.len():
            return Err(gap_at(node, node_name(node)))
        let fields: list[Term] = []
        for index in 0..kinds.len():
            let child = node.children.get(index)
            if shares and child.kind == 'TupleLiteral':
                let inner = try self.tuple_value(child, true)
                fields.append(inner)
                continue
            let value = try self.part(child, kinds.get(index))
            fields.append(shares ? value : self.contents(value, self.cells))
        return Ok(self.built(kind, 0, fields))

    # `point.x`, `line.first.x` or `value.method()`, where every step has the one after it as its child.
    fn member(self, node: Node) -> Result[Option[Term], Gap]:
        let value: Term = hidden_term('none', 'none')
        let member = node.children.get(node.children.len() - 1)
        if node.kind == 'ReceiverMember':
            value := try self.any_value(node.children.get(0))
        else:
            let cell = self.find_cell(node.value)
            if cell < 0:
                return self.module_member(node, member)
            value := self.cell_value(cell)
            if (self.program.is_option(self.frame.unit, value.kind) and
                    (member.kind != 'CallExpression' or member.value in method_names())):
                let inner = refinement_storage(self.program.arguments(self.frame.unit, value.kind).get(0))
                value := try self.narrowed(value, node, inner)
        let found: Option[Term] = None
        loop true:
            if member.kind == 'CallExpression':
                found := try self.method_call(member, value, node)
            else if value.form == FORM_SUM and self.program.is_product(self.frame.unit, value.kind):
                let names = self.program.cases(self.frame.unit, value.kind).get(0).names
                let place: int64 = -1
                for at in 0..names.len():
                    if names.get(at) == member.value:
                        place := at
                if place < 0:
                    return Err(gap_at(node, node_name(node)))
                found := value.cases.get(0).parts.get(place)
            else:
                return Err(gap_at(node, node_name(node)))
            if member.children.len() == 0 or member.kind == 'CallExpression':
                break
            if found is Term:
                value := found
            member := member.children.get(0)
        if found is Term:
            let kind = self.annotation(node)
            if refinement_storage(kind) != found.kind:
                let _ = try self.kind_of(node)
                return Err(gap_at(node, node_name(node)))
        return Ok(found)

    # `module.f(x)` or `module.name`.
    fn module_member(self, node: Node, member: Node) -> Result[Option[Term], Gap]:
        if member.kind != 'CallExpression' and member.children.len() == 0:
            let kind = refinement_storage(self.annotation(node))
            if self.program.enumeration(self.frame.unit, kind) is not None:
                let cases = self.program.cases(self.frame.unit, kind)
                for index in 0..cases.len():
                    if cases.get(index).name == member.value and cases.get(index).names.len() == 0:
                        return Ok(self.built(kind, index, []))
        let other = self.program.module_alias(self.frame.unit, node.value)
        if other is int64:
            if member.kind == 'CallExpression':
                let target = self.program.member_function(other, member.value)
                if target is Target:
                    return self.call_target(member, target)
                return Err(gap_at(node, `the call of '{member.value}'`))
            let value = try self.module_value(node, member.value, other)
            return Ok(value)
        let constant_value = self.program.units.get(self.frame.unit).constants.get(node.value)
        if constant_value is ModuleConstant:
            let held = try self.module_value(node, node.value, self.frame.unit)
            if member.kind == 'CallExpression':
                return self.method_call(member, held, node)
        if member.kind == 'CallExpression':
            return Err(gap_at(node, `the call of '{member.value}'`))
        return Err(gap_at(node, `the variable '{node.value}' of the module`))

    fn method_call(self, member: Node, value: Term, node: Node) -> Result[Option[Term], Gap]:
        if value.form == FORM_REF or value.form == FORM_SEQ:
            return self.list_method(member, value, node)
        if member.value == 'len' and value.form == FORM_SUM and value.kind == 'string' and member.children.len() == 0:
            return Ok(self.text_length(value))
        if (member.value == 'clone' and member.children.len() == 0 and value.form == FORM_SUM and
                self.program.is_product(self.frame.unit, value.kind) and
                self.program.runs_no_method(self.frame.unit, value.kind)):
            return Ok(value)
        return Err(gap_at(node, `the call of '{member.value}'`))
