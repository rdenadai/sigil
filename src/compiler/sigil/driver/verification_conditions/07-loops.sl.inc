    # Loops: one iteration stands for all of them. The variables that a loop
    # changes get values of which nothing is known but the invariant. From that
    # state the test and the body are followed once.

    fn changed_names(self, node: Node) -> list[string]:
        let names: set[string] = {}
        for part in nodes_of([node]):
            if part.kind == 'AssignmentExpression':
                let target = part.children.get(0)
                if target.kind == 'Identifier':
                    names.add(target.value)
            else if part.kind == 'DestructuringAssignment':
                for item in nodes_of([part.children.get(1)]):
                    if item.kind in ['IdentifierPattern', 'BindingPattern', 'RestPattern']:
                        names.add(item.value)
        let found: list[string] = []
        for name in names:
            let at = found.len()
            loop at > 0 and name < found.get(at - 1):
                at -= 1
            found.insert(at, name)
        return found

    fn follow_loop(self, node: Node) -> Result[None, Gap]:
        if self.unrun:
            return Err(gap_at(node, 'a loop of a function without a contract in the call of a lemma'))
        self.has_loop := true
        let is_for = node.kind == 'ForStatement'
        let range: Option[RangeValues] = None
        let source: Option[Term] = None
        let bindings: list[Node] = []
        if is_for:
            bindings := node.children.get(0).children
            let written = node.children.get(1)
            let kind = self.annotation(written)
            if kind != '' and self.program.is_list(self.frame.unit, refinement_storage(kind)):
                source := try self.any_value(written)
            else:
                range := try self.range_values(node, written, kind)
        let block = node.children.get(node.children.len() - 1)
        let checks: list[Node] = []
        let measures: list[Node] = []
        for part in block.children:
            if part.kind == 'ContractClause':
                if part.value == 'invariant' or part.value == 'decreases':
                    checks.append(part)
                if part.value == 'decreases':
                    measures.append(part)
        let variable: Option[Term] = None
        if range is RangeValues:
            variable := range.first
        try self.loop_checks(node, checks, variable, true)
        # The values of the measures before the first test are havoced with the other variables.
        let held: list[Term] = []
        for part in measures:
            held.append(self.script.declare('int64'))
        for name in self.changed_names(node):
            let cell = self.find_cell(name)
            if cell >= 0:
                let old = self.cell_value(cell)
                if self.program.can_hold_list(self.frame.unit, old.kind):
                    return Err(gap_at(node, 'a loop that gives a variable another list'))
                let fresh = try self.unknown(self.declared_kinds.get(cell, old.kind))
                self.cells.set(cell, fresh)
                if self.site is None:
                    self.loop_states.set(name, fresh)
        let lists = self.change_lists(node)
        let fixed = true
        let walk = source is not None
        if source is Term:
            fixed := source.form != FORM_REF or not lists.grown.contains(source.cell)
        if range is None and measures.len() == 0 and not (walk and fixed):
            self.partial := true
        let cursor: Term = constant(0, 'int64')
        if range is RangeValues:
            cursor := self.range_cursor(range, bindings.get(0).value)
        # The same check ran right before.
        let trusting = self.trusting
        self.trusting := true
        let measured: int64 = 0
        for part in checks:
            if self.refused_at(part):
                continue
            let at: Option[Term] = None
            if range is RangeValues:
                at := cursor
            if part.value == 'invariant':
                let holds = try self.read_check(node, part, at)
                self.assume(holds)
            else:
                let last = held.get(measured)
                measured += 1
                let holds = try self.smaller_than(node, part, at, last, '#descent')
                self.assume(holds)
        self.trusting := trusting
        let around = LoopFrame()
        self.frame.loops.append(around)
        self.loops += 1
        self.inside += 1
        let now: list[Term] = []
        if range is RangeValues:
            let made = self.fork(self.range_takes(range, cursor))
            if self.path != 'false':
                now := try self.iteration(block, bindings, [cursor])
            self.other_way(made)
            if self.path != 'false':
                self.leave(around.leaves)
            let _ = self.join_ways(made)
        else if source is Term:
            let place = self.walk_place(source, fixed)
            let size = length_of(self.contents(source, self.cells))
            let made = self.fork(self.script.compare('<', place, size).text)
            if self.path != 'false':
                let found = try self.found_at(bindings, source, place)
                now := try self.iteration(block, bindings, found)
            self.other_way(made)
            if self.path != 'false':
                self.leave(around.leaves)
            let _ = self.join_ways(made)
        else:
            let tests = node.children.get(0).children
            if tests.len() == 0:
                now := try self.iteration(block, [], [])
            else:
                let holds = try self.truth(tests.get(0))
                let made = self.fork(holds)
                if self.path != 'false':
                    now := try self.iteration(block, [], [])
                self.other_way(made)
                if self.path != 'false':
                    self.leave(around.leaves)
                let _ = self.join_ways(made)
        if self.path != 'false':
            self.leave(around.again)
        let _ = self.frame.loops.pop()
        try self.check_lists(lists, around, node)
        if self.merge_ways(around.again):
            let following: Option[Term] = None
            if range is RangeValues:
                following := try self.range_following(node, checks, range, cursor, around)
            let at: int64 = 0
            for part in checks:
                if part.value == 'invariant':
                    try self.loop_check(node, part, following, false, '')
                else:
                    if at < now.len():
                        let site = arithmetic_proof_site(part.token, 'loop', 'descent')
                        let watched = self.watch(self.is_own_check(), site, 'check', [part])
                        try self.descent_check(node, part, following, now.get(at))
                        self.unwatch(watched)
                    at += 1
        self.inside -= 1
        let _ = self.merge_ways(around.leaves)
        return Ok(None)

    fn descent_check(self, node: Node, part: Node, following: Option[Term], before: Term) -> Result[None, Gap]:
        let holds = try self.smaller_than(node, part, following, before, '#descent')
        let tick = '`'
        let text = `the value of {tick}{self.clause_text(part)}{tick} gets smaller in each iteration`
        self.oblige(holds, text, part)
        return Ok(None)

    # The value at the next test is smaller, where the one before is not negative: only there it is computed.
    fn smaller_than(self, node: Node, part: Node, at: Option[Term], before: Term, mark: string) -> Result[string, Gap]:
        let unset = self.script.compare('<', before, constant(0, 'int64')).text
        let made = self.fork(self.script.negated(unset))
        let smaller = 'true'
        if self.path != 'false':
            self.copy_mark := mark
            let again = self.read_measure(node, part, at)
            self.copy_mark := ''
            let value = try again
            smaller := self.script.compare('<', value, before).text
        self.other_way(made)
        let _ = self.join_ways(made)
        return Ok(self.script.either(unset, smaller))

    # Whether a check of the loop has no proof. Of a `decreases`, only the one that compares the values is assumed.
    fn refused_at(self, part: Node) -> bool:
        let site = `{node_site(part)}|`
        let end = part.value == 'decreases' ? ' gets smaller in each iteration' : ''
        for key in self.refused:
            if key.starts_with(site) and key.ends_with(end):
                return true
        return false

    # One iteration: the names of the loop, the value of each measure, and the statements.
    fn iteration(self, block: Node, bindings: list[Node], values: list[Term]) -> Result[list[Term], Gap]:
        self.push_scope()
        for index in 0..values.len():
            self.declare_name(bindings.get(index).value, values.get(index))
        let now: list[Term] = []
        for part in block.children:
            if part.kind == 'ContractClause' and part.value == 'decreases':
                let site = arithmetic_proof_site(part.token, 'loop', 'nonnegative')
                let watched = self.watch(self.is_own_check(), site, 'check', [part])
                let value = try self.measure_value(part)
                now.append(value)
                let tick = '`'
                let text = `the value of {tick}{self.clause_text(part)}{tick} is at least 0 when an iteration starts`
                self.oblige(self.script.compare('>=', value, constant(0, 'int64')).text, text, part)
                self.unwatch(watched)
        try self.statements(block.children)
        self.pop_scope()
        return Ok(now)

    # End the way that is followed, whose state goes on in another place.
    fn leave(self, states: list[Way]) -> None:
        states.append(Way(self.path, copy_cells(self.cells)))
        self.path := 'false'

    # Go on from states of which only one can be the real one.
    fn merge_ways(self, states: list[Way]) -> bool:
        if states.len() == 0:
            self.path := 'false'
            return false
        self.path := states.get(0).path
        self.cells := states.get(0).cells
        for index in 1..states.len():
            let other = states.get(index)
            self.cells := self.join_cells(other.path, other.cells, self.cells)
            self.path := self.script.either(other.path, self.path)
        return true

    # What has to hold before the first test of a loop, or before the next one.
    fn loop_checks(self, node: Node, checks: list[Node], variable: Option[Term], starts: bool) -> Result[None, Gap]:
        for part in checks:
            if part.value == 'invariant':
                try self.loop_check(node, part, variable, starts, '')
        return Ok(None)

    fn names_variable(self, node: Node, part: Node) -> bool:
        if node.kind != 'ForStatement':
            return false
        for binding in node.children.get(0).children:
            if uses_name(part.children.get(0), binding.value):
                return true
        return false

    fn loop_check(self, node: Node, part: Node, variable: Option[Term], starts: bool, text: string) -> Result[None, Gap]:
        # Only a loop over a range has a value for its variable before the first iteration and after the last one.
        if variable is None and self.names_variable(node, part):
            return Ok(None)
        let site = arithmetic_proof_site(part.token, 'loop', 'invariant')
        let watched = self.watch(self.is_own_check(), site, 'check', [part])
        let holds = try self.read_check(node, part, variable)
        let tick = '`'
        let when = starts ? 'before the loop' : 'after each iteration'
        self.oblige(holds, `{tick}{self.clause_text(part)}{tick} holds {when}`, part, clause_message(part))
        self.unwatch(watched)
        return Ok(None)

    fn open_check(self, node: Node, variable: Option[Term]) -> None:
        self.push_scope()
        if variable is Term:
            self.declare_name(node.children.get(0).children.get(0).value, variable)

    # Read a clause with the names around the loop, and the variable of a range.
    fn read_check(self, node: Node, part: Node, variable: Option[Term]) -> Result[string, Gap]:
        self.open_check(node, variable)
        let specifying = self.specifying
        self.specifying := true
        let holds = try self.truth(part.children.get(0))
        self.specifying := specifying
        self.pop_scope()
        return Ok(holds)

    fn read_measure(self, node: Node, part: Node, variable: Option[Term]) -> Result[Term, Gap]:
        self.open_check(node, variable)
        let value = try self.value_of(part.children.get(0))
        if width_of(value.kind) == 0:
            return Err(gap_at(part, `a value of type {self.shown(value.kind)}`))
        self.pop_scope()
        return Ok(self.script.widen(value, 'int64'))

    # Ranges.

    fn range_values(self, node: Node, source: Node, kind: string) -> Result[RangeValues, Gap]:
        let problem = 'a loop over something other than a list or a range like `0..n`'
        if source.kind != 'RangeExpression' or not kind.starts_with('range['):
            return Err(gap_at(node, problem))
        let element = refinement_storage(kind.slice(6, kind.len() - 1))
        if width_of(element) == 0 or node.children.get(0).children.len() != 1:
            return Err(gap_at(node, problem))
        let first = try self.convert(source.children.get(0), element)
        let one = try self.plain(first, source.children.get(0))
        let last = try self.convert(source.children.get(1), element)
        let other = try self.plain(last, source.children.get(1))
        let down = self.script.compare('>', one, other).text
        return Ok(RangeValues(one, other, down, source.value == '..='))

    # Whether a range that is written out, which can count down, has a number.
    fn within_range(self, item: Term, source: Node, node: Node) -> Result[string, Gap]:
        let written = self.annotation(source)
        let element = written.starts_with('range[') ? refinement_storage(written.slice(6, written.len() - 1)) : item.kind
        let kind = item.kind
        if element != item.kind:
            kind := item.kind == 'int64' or element == 'int64' ? 'int64' : 'int32'
        let wide = try self.widened(item, kind, node)
        let low = try self.value_of(source.children.get(0))
        let first = try self.widened(low, kind, source.children.get(0))
        let high = try self.value_of(source.children.get(1))
        let last = try self.widened(high, kind, source.children.get(1))
        let end = source.value == '..=' ? '<=' : '<'
        let above = self.script.compare('<=', first, wide).text
        let up = self.script.both(above, self.script.compare(end, wide, last).text)
        let past = self.script.compare(end, last, wide).text
        let down = self.script.both(past, self.script.compare('<=', wide, first).text)
        return Ok(`(ite {self.script.compare('>', first, last).text} {down} {up})`)

    fn either_way(self, range: RangeValues, up: string, down: string) -> string:
        return `(ite {range.down} {down} {up})`

    # The next value of a range before some test, from its first value to the first one that it does not take.
    fn range_cursor(self, range: RangeValues, name: string) -> Term:
        let cursor = self.script.declare(range.first.kind)
        if self.site is None and name != '_':
            self.loop_states.set(name, cursor)
        let ends: list[string] = []
        for place in 0..2:
            let operator = place == 0 ? '<=' : '>='
            let change: int64 = place == 0 ? 1 : -1
            let end = self.script.compare(operator, cursor, range.last).text
            if range.inclusive:
                let after = self.script.step(range.last, change)
                let equal = self.script.compare('==', cursor, after).text
                let past = `(and {equal} (not {self.script.compare(operator, after, range.last).text}))`
                end := `(or {end} {past})`
            ends.append(end)
        let above = self.script.compare('>=', cursor, range.first).text
        let started = self.either_way(range, above, self.script.compare('<=', cursor, range.first).text)
        self.assume(`(and {started} {self.either_way(range, ends.get(0), ends.get(1))})`)
        return cursor

    # The test of a range.
    fn range_takes(self, range: RangeValues, cursor: Term) -> string:
        let same = range.inclusive ? '=' : ''
        let up = self.script.compare(`<{same}`, cursor, range.last).text
        let down = self.script.compare(`>{same}`, cursor, range.last).text
        return self.script.define('bool', self.either_way(range, up, down)).text

    # The value of the next iteration. A loop ends without a test when its type does not have that value.
    fn range_following(self, node: Node, checks: list[Node], range: RangeValues, cursor: Term,
                       around: LoopFrame) -> Result[Term, Gap]:
        let kind = cursor.kind
        let up = self.script.step(cursor, 1)
        let down = self.script.step(cursor, -1)
        let following = self.script.choose(range.down, down, up)
        let lowest = constant(lowest_of(kind), kind)
        let highest = constant(highest_of(kind), kind)
        let last = literal_number(range.last)
        if range.inclusive and (last is None or last == lowest_of(kind) or last == highest_of(kind)):
            let top = self.script.compare('==', cursor, highest).text
            let at_end = self.either_way(range, top, self.script.compare('==', cursor, lowest).text)
            let stops = self.script.define('bool', at_end).text
            let made = self.fork(stops)
            if self.path != 'false':
                for part in checks:
                    if part.value == 'invariant' and not self.names_variable(node, part):
                        try self.loop_check(node, part, None, false, '')
                self.leave(around.leaves)
            self.other_way(made)
            let _ = self.join_ways(made)
        return Ok(following)

    # Lists.

    fn lists_of(self, name: string) -> int64:
        let cell = self.find_cell(name)
        if cell < 0:
            return -1
        let value = self.cell_value(cell)
        return value.form == FORM_REF ? value.cell : -1

    # Forget the elements of each list that an iteration can change.
    fn change_lists(self, node: Node) -> ChangedLists:
        let grown: set[int64] = {}
        let written: set[int64] = {}
        for item in nodes_of([node]):
            if item.kind == 'ClassMemberAccess' and item.children.len() != 0:
                let inner = item.children.get(0)
                if inner.kind == 'CallExpression' and inner.value in ['set', 'append', 'clear', 'pop', 'insert', 'remove']:
                    let cell = self.lists_of(item.value)
                    if cell >= 0:
                        if inner.value == 'set':
                            written.add(cell)
                        else:
                            grown.add(cell)
            else if item.kind == 'CallExpression':
                let target = self.program.find(self.frame.unit, item.value)
                if target is Target and not target.routine.pure:
                    for cell in self.objects:
                        if not self.own.contains(cell):
                            grown.add(cell)
                    for argument in item.children:
                        if argument.kind == 'Identifier':
                            let cell = self.lists_of(argument.value)
                            if cell >= 0:
                                grown.add(cell)
        for cell in grown:
            let old = self.cells.get(cell)
            if old is Term:
                self.cells.set(cell, self.unknown_elements(old.kind))
        for cell in written:
            let old = self.cells.get(cell)
            if old is Term and not grown.contains(cell):
                self.cells.set(cell, self.unknown_elements(old.kind, length_of(old)))
        if self.site is None:
            for scope in self.frame.scopes:
                for name, cell in scope:
                    let value = self.cell_value(cell)
                    if value.form == FORM_REF and (grown.contains(value.cell) or written.contains(value.cell)):
                        self.loop_states.set(name, self.cell_value(value.cell))
        let before: map[int64, Term] = {}
        for cell in self.objects:
            let held = self.cells.get(cell)
            if held is Term:
                before.set(cell, held)
        return ChangedLists(before, grown, written, self.own.clone(), self.settled_count, self.touched)

    # An iteration has to leave the lists as the next one finds them, also where no name shows the change.
    fn check_lists(self, lists: ChangedLists, around: LoopFrame, node: Node) -> Result[None, Gap]:
        for cell, before in lists.before:
            for way in around.again:
                let after = way.cells.get(cell) ?? before
                if (lists.grown.contains(cell) or same_term(after, before) or
                        lists.written.contains(cell) and same_term(length_of(after), length_of(before))):
                    continue
                return Err(gap_at(node, 'a loop that changes a list in a function that it calls'))
        for cell in lists.own:
            if lists.before.contains(cell) and not self.own.contains(cell):
                return Err(gap_at(node, 'a loop that gives a list to other code'))
        if self.settled_count != lists.settled and self.touched != lists.touched:
            return Err(gap_at(node, 'a loop that calls a function and chooses between two lists'))
        return Ok(None)

    # The index of the next element before some test.
    fn walk_place(self, source: Term, fixed: bool) -> Term:
        let place = self.script.declare('int64')
        let zero = constant(0, 'int64')
        self.assume(self.script.compare('>=', place, zero).text)
        if fixed:
            let last = length_of(self.contents(source, self.cells))
            let starts = self.script.compare('==', place, zero).text
            self.assume(self.script.either(starts, self.script.compare('<=', place, last).text))
        return place

    # What an iteration gives to its names.
    fn found_at(self, bindings: list[Node], source: Term, place: Term) -> Result[list[Term], Gap]:
        let element = try self.read(self.contents(source, self.cells), place)
        let found: list[Term] = bindings.len() == 2 ? [place, element] : [element]
        for index in 0..found.len():
            let name = bindings.get(index).value
            if self.site is None and name != '_' and not name.starts_with('.'):
                self.loop_states.set(name, found.get(index))
        return Ok(found)

class RangeValues:
    pub first: Term
    pub last: Term
    pub down: string
    pub inclusive: bool

    fn new(first: Term, last: Term, down: string, inclusive: bool):
        self.first = first
        self.last = last
        self.down = down
        self.inclusive = inclusive

class ChangedLists:
    pub before: map[int64, Term]
    pub grown: set[int64]
    pub written: set[int64]
    pub own: set[int64]
    pub settled: int64
    pub touched: int64

    fn new(before: map[int64, Term], grown: set[int64], written: set[int64], own: set[int64], settled: int64,
           touched: int64):
        self.before = before
        self.grown = grown
        self.written = written
        self.own = own
        self.settled = settled
        self.touched = touched

# A clause that is written as `true` is no check of the program, so none is removed.
fn written_true(clause: Node) -> bool:
    let condition = clause.children.get(0)
    return condition.kind == 'BooleanLiteral' and condition.value == 'true'

export fn followed_conditions(program: Program, subject: Subject, proven: set[string],
                              refused: set[string] = {}) -> FollowResult:
    let follower = Follower(program, refused, proven)
    let gap: Option[Gap] = match follower.follow(subject):
        Ok(_) => None
        Err(problem) => problem
    let found = Conditions(follower.script, follower.obligations, follower.parameters, follower.calls, follower.partial,
                           follower.has_loop, follower.uses, follower.rests, subject.unit)
    found.checks := follower.checks
    found.traps := follower.traps
    if follower.too_deep:  # Whatever call it was in, the whole function is what has no translation.
        return FollowResult(found, gap_at(subject.node, TOO_DEEP))
    return FollowResult(found, gap)

# The conditions of a function, or why a part of it has no translation.
export class FollowResult:
    pub found: Conditions
    pub gap: Option[Gap]

    fn new(found: Conditions, gap: Option[Gap]):
        self.found = found
        self.gap = gap
