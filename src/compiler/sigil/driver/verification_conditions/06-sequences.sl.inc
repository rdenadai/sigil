    # Lists and arrays: a length, and the elements that a function reads. A list
    # is an object that several names can share, so its variable has a
    # reference, and the elements are in a cell of their own. A function can
    # change only the lists that it made and that nothing else can hold.

    fn shape(self, form: int64) -> Shape:
        self.shapes += 1
        return Shape(form, self.shapes)

    fn unknown_list(self, kind: string, lists: int64) -> Result[Term, Gap]:
        if lists == INSIDE:
            return Ok(self.script.hide(kind))
        let value = self.unknown_elements(kind)
        return Ok(lists == FROZEN ? value : self.new_list(value))

    fn unknown_elements(self, kind: string, length: Option[Term] = None) -> Term:
        let size: Term = constant(0, 'int64')
        let fixed = self.program.base(self.frame.unit, kind) == 'array'
        if fixed:
            let count = integer_literal(self.program.arguments(self.frame.unit, kind).get(1))
            if count is int64:
                size := constant(count, 'int64')
        else if length is Term:
            size := length
        else:
            size := self.script.declare('int64')
            self.state_fact(self.within(size, constant(MOST_LENGTH + 1, 'int64')))
        return seq_term(kind, size, self.shape(SHAPE_UNKNOWN))

    # A list that is an object of its own.
    fn new_list(self, value: Term) -> Term:
        self.cell += 1
        self.objects.add(self.cell)
        self.cells.set(self.cell, value)
        return ref_term(value.kind, self.cell)

    fn made_list(self, value: Term) -> Term:
        let made = self.new_list(value)
        self.own.add(made.cell)
        return made

    fn items_of(self, kind: string, items: list[Term]) -> Term:
        let shape = self.shape(SHAPE_ITEMS)
        shape.items := items
        return seq_term(kind, constant(items.len(), 'int64'), shape)

    # `[1, ...others]` or `![1, 2]`.
    fn list_value(self, node: Node) -> Result[Term, Gap]:
        let kind = try self.kind_of(node)
        if not self.program.is_list(self.frame.unit, kind):
            return Err(gap_at(node, node_name(node)))
        let element = self.program.element_of(self.frame.unit, kind)
        let found: Option[Term] = None
        let items: list[Term] = []
        for child in node.children:
            if child.kind != 'SpreadExpression':
                let value = try self.list_element(child, element)
                items.append(value)
                continue
            if items.len() != 0:
                found := self.joined(found, self.items_of(kind, items))
                items := []
            let spread = try self.any_value(child.children.get(0))
            let source = self.contents(spread, self.cells)
            if (source.form != FORM_SEQ or
                    refinement_storage(element) != refinement_storage(self.program.element_of(self.frame.unit, source.kind))):
                return Err(gap_at(child, 'a spread of something other than such a list'))
            let shape = source.shape
            if shape is Shape:
                found := self.joined(found, seq_term(kind, length_of(source), shape))
        if items.len() != 0:
            found := self.joined(found, self.items_of(kind, items))
        if found is Term:
            return Ok(self.made_list(found))
        return Ok(self.made_list(self.items_of(kind, [])))

    fn joined(self, first: Option[Term], second: Term) -> Term:
        if first is not Term:
            return second
        let length = self.script.binary('+', length_of(first), length_of(second)).value
        self.assume(self.within(length, constant(MOST_LENGTH + 1, 'int64')))
        let shape = self.shape(SHAPE_JOINED)
        shape.first := first
        shape.second := second
        return seq_term(first.kind, length, shape)

    # What goes into a list. A list in there can be changed through it.
    fn list_element(self, node: Node, kind: string) -> Result[Term, Gap]:
        let value = try self.part(node, kind)
        if self.holds_ref(value):
            self.share(value)
            return Ok(self.script.hide(value.kind))
        return Ok(value)

    # Sharing.

    fn holds_ref(self, value: Term) -> bool:
        if value.form == FORM_SUM:
            for entry in value.cases:
                if entry.present:
                    for part in entry.parts:
                        if self.holds_ref(part):
                            return true
            return false
        return value.form == FORM_REF

    # Other code can hold the lists of a value from here on.
    fn share(self, value: Term) -> None:
        if value.form == FORM_REF:
            let _ = self.own.remove(value.cell)
        else if value.form == FORM_SUM:
            for entry in value.cases:
                if entry.present:
                    for part in entry.parts:
                        self.share(part)

    # A value with the elements that its lists have now.
    fn contents(self, value: Term, cells: map[int64, Term]) -> Term:
        if value.form == FORM_REF:
            return cells.get(value.cell) ?? value
        if value.form == FORM_SUM and self.holds_ref(value):
            let cases: list[CaseValue] = []
            for entry in value.cases:
                let parts: list[Term] = []
                for part in entry.parts:
                    parts.append(self.contents(part, cells))
                cases.append(CaseValue(entry.present, parts))
            return sum_term(value.kind, tag_of(value), cases)
        return value

    # Whether a term says all of a value: it leads to no list and no object that keeps its name and changes.
    fn is_settled(self, value: Term) -> bool:
        if value.form == FORM_SUM:
            for entry in value.cases:
                if entry.present:
                    for part in entry.parts:
                        if not self.is_settled(part):
                            return false
            return true
        let kind = value.form == FORM_SEQ ? self.program.element_of(self.frame.unit, value.kind) : value.kind
        return self.program.never_changes(self.frame.unit, kind)

    # An equal value whose lists are other objects, with these elements.
    fn made_again(self, value: Term, contents: Term) -> Term:
        if value.form == FORM_REF:
            return self.new_list(contents)
        if value.form == FORM_SUM and self.holds_ref(value):
            let cases: list[CaseValue] = []
            for index in 0..value.cases.len():
                let entry = value.cases.get(index)
                let parts: list[Term] = []
                for place in 0..entry.parts.len():
                    parts.append(self.made_again(entry.parts.get(place), contents.cases.get(index).parts.get(place)))
                cases.append(CaseValue(entry.present, parts))
            return sum_term(value.kind, tag_of(value), cases)
        return value

    # The value of one of two ways, whose lists have the elements in the cells `one` and `other`.
    fn choose_values(self, condition: string, first: Term, second: Term, one: map[int64, Term],
                     other: map[int64, Term]) -> Term:
        if condition != 'true' and condition != 'false' and self.differ(first, second):
            return self.script.choose(condition, self.settle(first, one), self.settle(second, other))
        return self.script.choose(condition, first, second)

    # Whether two values have different lists in the same place.
    fn differ(self, first: Term, second: Term) -> bool:
        if first.form == FORM_SUM and second.form == FORM_SUM:
            for index in 0..first.cases.len():
                let one = first.cases.get(index)
                let other = second.cases.get(index)
                if not one.present or not other.present:
                    continue
                for place in 0..one.parts.len():
                    if self.differ(one.parts.get(place), other.parts.get(place)):
                        return true
            return false
        return not same_term(first, second) and (first.form == FORM_REF or second.form == FORM_REF)

    fn settle(self, value: Term, cells: map[int64, Term]) -> Term:
        self.share(value)
        self.settled_count += 1
        return self.contents(value, cells)

    # The cells of before two ways, after them.
    fn join_cells(self, condition: string, first: map[int64, Term], second: map[int64, Term]) -> map[int64, Term]:
        let joined_cells: map[int64, Term] = {}
        for cell, value in second:
            let other = first.get(cell)
            if other is Term:
                joined_cells.set(cell, self.choose_values(condition, other, value, first, second))
        # A list that only one of them made: a value of that way can lead to it.
        for cells in [first, second]:
            for cell, value in cells:
                if self.objects.contains(cell) and not joined_cells.contains(cell):
                    joined_cells.set(cell, value)
        return joined_cells

    # Another function ran, which can change every list that it can reach.
    fn forget_shared(self, node: Node) -> Result[None, Gap]:
        if self.settled_count != 0:
            return Err(gap_at(node, 'a call that can change a list, after a choice between two lists'))
        self.touched += 1
        for cell in self.objects:
            if self.own.contains(cell):
                continue
            let held = self.cells.get(cell)
            if held is Term:
                self.cells.set(cell, self.unknown_elements(held.kind))
        return Ok(None)

    # Reading.

    # Whether an index is from 0 to before `end`.
    fn within(self, index: Term, end: Term) -> string:
        let above = self.script.compare('<=', constant(0, index.kind), index).text
        return self.script.both(above, self.script.compare('<', index, end).text)

    # The element at an index that is known to be inside.
    fn read(self, value: Term, index: Term) -> Result[Term, Gap]:
        let shape = value.shape
        if shape is not Shape:
            return Ok(hidden_term('none', 'none'))
        if shape.form == SHAPE_UNKNOWN:
            return self.read_unknown(value, shape, index)
        if shape.form == SHAPE_CHANGED:
            let place = shape.index ?? index
            let written = shape.value ?? index
            let same = self.script.compare('==', index, place).text
            if same == 'true' or same_term(index, place):
                return Ok(written)
            let below = try self.read(shape.base ?? value, index)
            return Ok(self.choose_values(same, written, below, self.cells, self.cells))
        if shape.form == SHAPE_CHOSEN:
            let one = try self.read(shape.first ?? value, index)
            let other = try self.read(shape.second ?? value, index)
            return Ok(self.choose_values(shape.condition, one, other, self.cells, self.cells))
        if shape.form == SHAPE_JOINED:
            let first = shape.first ?? value
            let second = shape.second ?? value
            let position = literal_number(index)
            let start = literal_number(length_of(first))
            if position is int64 and start is int64:
                if position < start:
                    return self.read(first, index)
                return self.read(second, constant(position - start, 'int64'))
            let inside = self.script.compare('<', index, length_of(first)).text
            # Below the first length this has no meaning, and nobody reads it. It cannot overflow.
            let rest = self.script.binary('-', index, length_of(first)).value
            let one = try self.read(first, index)
            let other = try self.read(second, rest)
            return Ok(self.choose_values(inside, one, other, self.cells, self.cells))
        let position = literal_number(index)
        if position is int64 and position >= 0 and position < shape.items.len():
            return Ok(shape.items.get(position))
        if shape.items.len() == 0 or shape.items.len() > MOST_ITEMS:
            return self.unknown(self.program.element_of(self.frame.unit, value.kind), lists=INSIDE)
        let found = shape.items.get(shape.items.len() - 1)
        let place = shape.items.len() - 1
        loop place > 0:
            place -= 1
            let here = self.script.compare('==', index, constant(place, 'int64')).text
            found := self.choose_values(here, shape.items.get(place), found, self.cells, self.cells)
        return Ok(found)

    fn value_parts(self, value: Term) -> list[Term]:
        if value.form == FORM_SUM:
            let found: list[Term] = [tag_of(value)]
            for entry in value.cases:
                if entry.present:
                    for item in entry.parts:
                        for part in self.value_parts(item):
                            found.append(part)
            return found
        if value.form == FORM_SEQ:
            return [length_of(value)]
        if value.form == FORM_VALUE:
            return [value]
        return []

    fn read_unknown(self, value: Term, shape: Shape, index: Term) -> Result[Term, Gap]:
        for place in 0..shape.places.len():
            if same_term(shape.places.get(place), index):
                return Ok(shape.elements.get(place))
        let path = self.path
        self.path := self.within(index, length_of(value))
        let element = self.program.element_of(self.frame.unit, value.kind)
        if element.starts_with('float'):
            return Err(Gap(`a value of type {element}`))
        let found = try self.unknown(element, lists=INSIDE)
        self.path := path
        if shape.places.len() < MOST_READS:
            for place in 0..shape.places.len():
                let known = shape.places.get(place)
                let same = self.script.compare('==', known, index).text
                if literal_number(known) is None or literal_number(index) is None:
                    let ones = self.value_parts(shape.elements.get(place))
                    let others = self.value_parts(found)
                    for at in 0..ones.len():
                        if at >= others.len():
                            break
                        let equal = self.script.compare('==', ones.get(at), others.get(at)).text
                        self.state_fact(self.script.either(self.script.negated(same), equal))
        shape.places.append(index)
        shape.elements.append(found)
        for law in copy_laws(shape.laws):
            try self.apply_law(law, index, law.left)
        return Ok(found)

    fn element_at(self, value: Term, index: Term, node: Node) -> Result[Term, Gap]:
        let removal = arithmetic_proof_site(node.token, refinement_storage(value.kind), 'get')
        self.oblige(self.within(index, length_of(value)), 'this index is inside of the sequence', node, removal=removal)
        return self.read(value, index)

    # Statements about every element.

    # Whether no element of `left` is `right`, or whether two lists have equal elements at an index.
    fn law_holds(self, contains: bool, left: Term, right: Term, index: Term, node: Option[Node]) -> Result[string, Gap]:
        let at: Node = node ?? Node('', '', Token { kind: '', value: '', line: 0, column: 0, end_column: 0 }, [])
        let one = try self.read(left, index)
        if contains:
            let same = try self.same_values(one, right, at)
            return Ok(self.script.negated(same))
        let other = try self.read(right, index)
        return self.same_values(one, other, at)

    fn apply_law(self, law: Law, index: Term, left: Term) -> Result[None, Gap]:
        let applies = self.script.both(law.answer, self.within(index, law.length))
        let holds = try self.law_holds(law.contains, left, law.right, index, None)
        self.state_fact(self.script.either(self.script.negated(applies), holds))
        return Ok(None)

    # For an unknown length the solver gets no quantifier: when the answer is
    # yes, it holds for each index that is read, and when it is no, there is an
    # index for which it does not hold.
    fn every(self, length: Term, contains: bool, left: Term, right: Term, node: Node) -> Result[string, Gap]:
        let most = self.most_of(left)
        if not contains:
            let other = self.most_of(right)
            if most < 0 or other >= 0 and other < most:
                most := other
        if most >= 0 and most <= MOST_ITEMS:
            let result = 'true'
            for place in 0..most:
                let index = constant(place, 'int64')
                let away = self.script.negated(self.script.compare('<', index, length).text)
                let holds = try self.law_holds(contains, left, right, index, node)
                result := self.script.both(result, self.script.either(away, holds))
            return Ok(result)
        let answer = self.script.declare('bool').text
        let away = self.script.declare('int64')
        let inside = self.within(away, length)
        let there = try self.law_holds(contains, left, right, away, node)
        let fails = self.script.both(inside, self.script.negated(there))
        self.state_fact(self.script.either(answer, fails))
        let law = Law(answer, length, contains, left, right)
        let sources: list[Term] = contains ? [left] : [left, right]
        for source in sources:
            for index in self.places_of(source, law):
                try self.apply_law(law, index, left)
        return Ok(answer)

    # A number of elements that a list never has more of, or -1.
    fn most_of(self, value: Term) -> int64:
        let count = literal_number(length_of(value))
        if count is int64:
            return count
        let shape = value.shape
        if shape is not Shape or shape.form == SHAPE_UNKNOWN:
            return -1
        if shape.form == SHAPE_CHANGED:
            let base = self.most_of(shape.base ?? value)
            return base < 0 ? -1 : base + 1
        if shape.form == SHAPE_ITEMS:
            return shape.items.len()
        let one = self.most_of(shape.first ?? value)
        let other = self.most_of(shape.second ?? value)
        if one < 0 or other < 0:
            return -1
        if shape.form == SHAPE_CHOSEN:
            return one > other ? one : other
        return one + other

    # The indices of which something is known; the law is kept for the ones that are read later.
    fn places_of(self, value: Term, law: Law) -> list[Term]:
        let shape = value.shape
        if shape is not Shape:
            return []
        if shape.form == SHAPE_UNKNOWN:
            shape.laws.append(law)
            return copy_terms(shape.places)
        if shape.form == SHAPE_CHANGED:
            let found: list[Term] = [shape.index ?? value]
            for index in self.places_of(shape.base ?? value, law):
                found.append(index)
            return found
        if shape.form == SHAPE_CHOSEN:
            let found = self.places_of(shape.first ?? value, law)
            for index in self.places_of(shape.second ?? value, law):
                found.append(index)
            return found
        if shape.form == SHAPE_JOINED:
            # The elements of the second part have other indices there, so nothing is said of them.
            return self.places_of(shape.first ?? value, law)
        let found: list[Term] = []
        let count = shape.items.len() < MOST_ITEMS ? shape.items.len() : MOST_ITEMS
        for place in 0..count:
            found.append(constant(place, 'int64'))
        return found

    fn same_lists(self, left: Term, right: Term, node: Node) -> Result[string, Gap]:
        let one = left.shape
        let other = right.shape
        if one is Shape and other is Shape and one.id == other.id and same_term(length_of(left), length_of(right)):
            # Every element is equal to itself, unless it is a number like nan, which has no translation.
            let element = try self.unknown(self.program.element_of(self.frame.unit, left.kind), lists=INSIDE)
            let _ = try self.same_values(element, element, node)
            return Ok('true')
        let lengths = self.script.compare('==', length_of(left), length_of(right)).text
        if literal_number(length_of(left)) is not None and literal_number(length_of(right)) is not None and lengths == 'false':
            return Ok('false')
        let held = try self.every(length_of(left), false, left, right, node)
        return Ok(self.script.both(lengths, held))

    fn contains_item(self, value: Term, wanted: Term, node: Node) -> Result[Term, Gap]:
        let held = try self.every(length_of(value), true, value, wanted, node)
        return Ok(value_term('bool', self.script.negated(held)))

    # Methods.

    fn list_method(self, call: Node, target: Term, node: Node) -> Result[Option[Term], Gap]:
        let value = self.contents(target, self.cells)
        let name = call.value
        let arguments = call.children
        for child in arguments:
            if child.kind == 'NamedArgument' or child.kind == 'SpreadExpression':
                return Err(gap_at(node, 'a call with a named or a spread argument'))
        let element = self.program.element_of(self.frame.unit, value.kind)
        if name == 'len' and arguments.len() == 0:
            return Ok(length_of(value))
        if name == 'clone' and self.program.runs_no_method(self.frame.unit, value.kind):
            return Ok(self.made_list(value))
        if name == 'get' and arguments.len() == 1:
            let index = try self.index_value(arguments.get(0))
            # The argument can have changed the list.
            let found = try self.element_at(self.contents(target, self.cells), index, call)
            return Ok(found)
        if name == 'contains' and arguments.len() == 1:
            let wanted = try self.part(arguments.get(0), element)
            let found = try self.contains_item(self.contents(target, self.cells), wanted, node)
            return Ok(found)
        if name == 'append' and arguments.len() == 1:
            let added = try self.list_element(arguments.get(0), element)
            let cell = try self.changeable(target, node)
            self.append_to(cell, added)
            return Ok(None)
        if name == 'set' and arguments.len() == 2:
            let index = try self.index_value(arguments.get(0))
            let written = try self.list_element(arguments.get(1), element)
            let cell = try self.changeable(target, node)
            let old = self.cell_value(cell)
            # Its check stays in the program: the runtime refuses the change of a list also for other reasons.
            self.oblige(self.within(index, length_of(old)), 'this index is inside of the sequence', call)
            let shape = self.shape(SHAPE_CHANGED)
            shape.base := old
            shape.index := index
            shape.value := written
            self.cells.set(cell, seq_term(old.kind, length_of(old), shape))
            return Ok(None)
        return Err(gap_at(node, `the call of '{name}'`))

    fn index_value(self, node: Node) -> Result[Term, Gap]:
        let value = try self.convert(node, 'int64')
        return self.plain(value, node)

    fn append_to(self, cell: int64, added: Term) -> None:
        let old = self.cell_value(cell)
        let length = self.script.binary('+', length_of(old), constant(1, 'int64')).value
        self.assume(self.within(length, constant(MOST_LENGTH + 1, 'int64')))
        let shape = self.shape(SHAPE_CHANGED)
        shape.base := old
        shape.index := length_of(old)
        shape.value := added
        self.cells.set(cell, seq_term(old.kind, length, shape))

    fn changeable(self, target: Term, node: Node) -> Result[int64, Gap]:
        if target.form != FORM_REF or not self.own.contains(target.cell):
            return Err(gap_at(node, 'a change of a list that other code can hold'))
        return Ok(target.cell)
