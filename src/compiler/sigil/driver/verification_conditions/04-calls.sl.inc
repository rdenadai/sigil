    # Calls: a function with a contract is known by that contract, and the body of any other one is followed.

    fn call(self, node: Node) -> Result[Option[Term], Gap]:
        let name = node.value
        if self.facts().comparisons.contains(node_site(node)):
            try self.comparison_assert(node)
            return Ok(None)
        for child in node.children:
            if child.kind == 'NamedArgument' or child.kind == 'SpreadExpression':
                return Err(gap_at(node, 'a call with a named or a spread argument'))
        if self.find_cell(name) >= 0:
            return Err(gap_at(node, `the call of '{name}'`))
        let target = self.program.find(self.frame.unit, name)
        if target is Target:
            return self.call_target(node, target)
        let kind = self.annotation(node)
        if kind.starts_with('.refined.'):
            let value = try self.converted(node, kind)
            return Ok(value)
        return self.builtin(node)

    fn comparison_assert(self, node: Node) -> Result[None, Gap]:
        let left = try self.any_value(node.children.get(0))
        let right = try self.any_value(node.children.get(1))
        let holds = try self.compare_values(node.value == 'assert_eq' ? '==' : '!=', left, right, node)
        let tick = '`'
        let end = clause_part(node, 'SourceEnd')
        let text = end is Node ? source_between(self.facts().unit.source, node.token, end.token) : node.value
        self.oblige(holds.text, `{tick}{text}{tick}`, node)
        return Ok(None)

    fn builtin(self, node: Node) -> Result[Option[Term], Gap]:
        let name = node.value
        if name == 'print' and node.children.len() == 1:
            try self.printed(node.children.get(0))
            return Ok(None)
        if name == 'Ok' or name == 'Err':
            let made = try self.outcome(node)
            return Ok(made)
        let unknown = `the call of '{name}'`
        if name == 'len' and node.children.len() == 1:
            let source = try self.any_value(node.children.get(0))
            let length = self.contents(source, self.cells)
            if length.form == FORM_SEQ:
                return Ok(length_of(length))
            if length.form == FORM_SUM and length.kind == 'string':
                return Ok(self.text_length(length))
        if name != 'abs' and name != 'min' and name != 'max':
            return Err(gap_at(node, unknown))
        let kind = try self.kind_of(node)
        let values: list[Term] = []
        for child in node.children:
            let value = try self.value_of(child)
            values.append(value)
        if width_of(kind) == 0 or values.len() != (name == 'abs' ? 1 : 2):
            return Err(gap_at(node, unknown))
        for value in values:
            if value.kind != kind:
                return Err(gap_at(node, unknown))
        let first = values.get(0)
        if name != 'abs':
            let second = values.get(1)
            let smaller = self.script.compare(name == 'min' ? '<' : '>', first, second).text
            return Ok(self.script.choose(smaller, first, second))
        if kind == 'byte':
            return Ok(first)
        let computed = self.script.negate(first)
        for check in computed.checks:
            let trap = arithmetic_proof_site(node.token, kind, 'abs')
            self.oblige(check.goal, `the absolute value fits {kind}`, node, trap=trap)
        let negative = self.script.compare('<', first, constant(0, kind)).text
        return Ok(self.script.choose(negative, computed.value, first))

    # `Positive(n)`: the value has to keep the conditions of its type.
    fn converted(self, node: Node, kind: string) -> Result[Term, Gap]:
        if node.children.len() != 1:
            return Err(gap_at(node, `the call of '{node.value}'`))
        let wide = try self.modelled(kind, node)
        let value = try self.convert(node.children.get(0), wide)
        try self.run_condition(node, node.value)
        let direct = self.is_own_check() and not self.unrun
        let watched = self.watch(direct, arithmetic_proof_site(node.token, kind, 'refinement'), 'check', [])
        self.foreign += 1
        let found: Option[Gap] = match self.check_conversion(node, kind, value):
            Ok(_) => None
            Err(problem) => problem
        self.foreign -= 1
        self.unwatch(watched)
        if found is Gap:
            if self.site is not None or found.site == node_site(node) or found.no_fact:
                return Err(found)
            let reason = found.reason.contains(node.value) ? found.reason : `{found.reason}, in '{node.value}'`
            return Err(gap_at(node, reason))
        return Ok(value)

    # The condition of a type is code of its own: when it may not end, a clause cannot run it.
    fn run_condition(self, node: Node, name: string) -> Result[None, Gap]:
        if not self.program.condition_may_not_end(self.frame.unit, node):
            return Ok(None)
        if self.in_clause():
            return Err(gap_at(node, `'{name}' in a condition, which may not end`))
        self.partial := true
        return Ok(None)

    # A condition that leads back to itself is a call of which only the result is known.
    fn check_result(self, node: Node, name: string, value: Term) -> Result[string, Gap]:
        if self.unrun:  # The call of a lemma gets no fact from such a condition.
            try self.rest_on(`. {name}`, node)  # It never has a complete proof.
        let result = try self.unknown('bool')
        self.calls.append(CallShown(name, [self.contents(value, self.cells)], result, self.path))
        return Ok(result.text)

    fn check_conversion(self, node: Node, kind: string, value: Term) -> Result[None, Gap]:
        let frame = self.frame
        let path = self.path
        let recurs = self.program.type_recurs(frame.unit, kind)
        for layout in self.program.refinements(frame.unit, kind):
            let unit = self.program.declaring(frame.unit, layout.node.value)
            let clause = layout.node.children.get(1)
            self.frame := Frame(unit, 'none')
            self.declare_name('value', value)
            let path = self.path
            let outer = self.enter_check(node, layout.source_name)
            let found = recurs ? self.check_result(node, layout.source_name, value) : self.truth(clause.children.get(0))
            self.leave_check(outer)
            let holds = try found
            if not self.unrun:
                self.path := path
            let start = clause_part(clause, 'SourceStart')
            let end = clause_part(clause, 'SourceEnd')
            let text = ''
            if start is Node and end is Node:
                text := source_between(self.facts().unit.source, start.token, end.token)
            self.frame := frame
            let tick = '`'
            self.oblige(holds, `{tick}{layout.source_name} requires {text}{tick}`, outer ?? node, clause_message(clause))
        return Ok(None)

    # The conditions of a type are code of their own, which the conversion calls: a check in them is reported there.
    fn enter_check(self, node: Node, name: string) -> Option[Node]:
        let outer = self.site
        if outer is not Node:
            self.site := node
        self.open.append(`. {name}`)
        self.open_names.append(name)
        return outer

    fn leave_check(self, outer: Option[Node]) -> None:
        self.site := outer
        let _ = self.open.pop()
        let _ = self.open_names.pop()

    fn call_target(self, node: Node, target: Target) -> Result[Option[Term], Gap]:
        let routine = target.routine
        let name = routine.name
        if routine.proof_only and self.lemma_call != node_site(node):
            try self.call_lemma(node, target)
            return Ok(None)
        if routine.effects.len() != 0:
            let plural = routine.effects.len() == 1 ? '' : 's'
            return Err(gap_at(node, `the call of '{name}', which has the effect{plural} {', '.join(routine.effects).replace('$entry.', '')}`))
        if routine.asynchronous or routine.generics.names.len() != 0:
            return Err(gap_at(node, `the call of '{name}'`))
        if routine.parameters.len() != node.children.len():
            return Err(gap_at(node, `the call of '{name}' without an argument that has a default`))
        let arguments: list[Term] = []
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            let wanted = try self.modelled(routine.parameter_types.get(index), argument, target.unit)
            let value = try self.convert(argument, wanted)
            arguments.append(value)
        let outer = self.site
        if outer is not Node:
            self.site := node
        let found = self.run_call(node, target, arguments)
        let failed: Option[Gap] = match found:
            Ok(_) => None
            Err(problem) => problem
        if failed is Gap:
            let mine = self.site
            if mine is Node and node_site(mine) == node_site(node) and failed.site != node_site(node) and not failed.no_fact:
                # The verified function has only the call; the code that has no translation is in another function.
                let reason = failed.reason.contains(name) ? failed.reason : `{failed.reason}, in '{name}'`
                self.site := outer
                return Err(gap_at(node, reason))
        self.site := outer
        return found

    fn has_contract(self, routine: Signature) -> bool:
        for part in routine.body:
            if part.kind == 'ContractClause' and not always_true(part):
                return true
        return false

    fn run_call(self, node: Node, target: Target, arguments: list[Term]) -> Result[Option[Term], Gap]:
        if self.has_contract(target.routine) or target.routine.proof_only or self.program.calls_itself(target):
            return self.by_contract(node, target, arguments)
        return self.inline_call(node, target, arguments)

    # Follow the body of a function in place of its call.
    fn inline_call(self, node: Node, target: Target, arguments: list[Term]) -> Result[Option[Term], Gap]:
        let source = self.program.source_of(target)
        if self.open.contains(source):
            return Err(gap_at(node, `'{target.routine.name}', which calls itself`))
        let frame = self.frame
        self.open.append(source)
        self.open_names.append(target.routine.name)
        self.enter(target, arguments)
        self.depth += CALL_DEPTH
        let followed = self.run_body(target)
        self.depth -= CALL_DEPTH
        let found = try followed
        let _ = self.open.pop()
        let _ = self.open_names.pop()
        self.frame := frame
        return Ok(found)

    # Run the statements of the function of the current frame, and merge its ways out.
    fn run_body(self, target: Target) -> Result[Option[Term], Gap]:
        let looped = self.loops
        let path = self.path
        try self.statements(target.routine.body)
        let results = self.frame.results
        let returns = self.frame.returns
        let ways: list[string] = []
        let ends: list[Way] = []
        for way in results:
            ways.append(way.path)
            ends.append(way)
        if returns == 'none':
            ways.append(self.path)
        if self.path != 'false' or ends.len() == 0:
            ends.append(Way(self.path, self.cells))
        # A check that fails stops the program, so whoever gets here took one of the ways out.
        self.path := path
        if self.unrun:
            self.path := self.any_of(ways)
        else if looped != self.loops:
            let left = self.any_of(ways)
            self.assume(left)
            if left == 'false':  # It only loops, so the call does not come back.
                self.path := 'false'
                if returns == 'none':
                    return Ok(None)
                let unknown = try self.unknown(returns)
                return Ok(unknown)
        # A call can change a list on each of its ways out. The last way is the one when no other was taken.
        self.cells := ends.get(ends.len() - 1).cells
        let values: list[Option[Term]] = []
        if returns != 'none':
            for way in results:
                values.append(way.value)
        else:
            for way in ends:
                values.append(None)
        let value: Option[Term] = None
        if values.len() != 0:
            value := values.get(values.len() - 1)
        if values.len() == 0 or returns != 'none' and value is None:
            let around = self.site
            return Err(gap_at(around is Node ? around : target.routine.body.get(0),
                              `'{target.routine.name}', which does not return`))
        let index = ends.len() - 1
        let other = values.len() - 1
        loop index > 0 and other > 0:
            index -= 1
            other -= 1
            let taken = ends.get(index)
            let found = values.get(other)
            if value is Term and found is Term:
                value := self.choose_values(taken.path, found, value, taken.cells, self.cells)
            for cell, held in taken.cells:
                if not self.objects.contains(cell):
                    continue
                let mine = self.cells.get(cell)
                if mine is Term:
                    let chosen = self.script.choose(taken.path, held, mine)
                    self.cells.set(cell, chosen)
                else:
                    self.cells.set(cell, held)
        return Ok(value)

    fn any_of(self, ways: list[string]) -> string:
        let found = 'false'
        for way in ways:
            found := self.script.either(found, way)
        return found

    fn in_clause(self) -> bool:
        return self.trusting or self.clauses > 0

    fn rest_on(self, source: string, node: Node) -> Result[None, Gap]:
        self.rests.add(source)
        if not self.proven.contains(source):
            let found = gap_at(node, 'a lemma without a complete proof')
            found.no_fact := true
            return Err(found)
        self.uses.add(source)
        return Ok(None)

    # No code of the call of a lemma runs, so none of its checks can stop the program.
    fn call_lemma(self, node: Node, target: Target) -> Result[None, Gap]:
        let source = self.program.source_of(target)
        if not self.program.verifies(target.unit):
            return Err(gap_at(node, `the lemma '{target.routine.name}' of another package`))
        self.rests.add(source)
        let frame = self.frame
        let cells = self.cells
        let site = self.site
        let trusting = self.trusting
        let open = self.open.clone()
        let names = self.open_names.clone()
        let path = self.path
        let outer = self.lemma_call
        let unrun = self.unrun
        self.lemma_call := node_site(node)
        self.unrun := true
        let found = self.call(node)
        let failed: Option[Gap] = match found:
            Ok(_) => None
            Err(problem) => problem
        self.path := path
        self.lemma_call := outer
        self.unrun := unrun
        if failed is Gap:
            if not failed.no_fact and self.proven.contains(source):
                return Err(failed)
            self.cells := cells
            self.site := site
            self.trusting := trusting
            self.open := open
            self.open_names := names
            self.frame := frame
        return Ok(None)

    # Whether a call starts another function of the recursion of the verified one.
    fn calls_again(self, target: Target) -> bool:
        if not self.program.has_measure(target.routine):
            return false
        let source = self.program.source_of(target)
        if self.defining:
            return self.defined_measure is Term and (source == self.defined_source or
                                                     self.program.reaches(target, self.defined_source))
        let subject = self.subject_target
        if subject is not Target or self.entry_measure is None or self.open.len() != 1:
            return false
        let own = self.program.source_of(subject)
        return source == own or self.program.reaches(target, own)

    # Use the contract of a function in place of its body: the caller keeps `requires`, and gets `ensures`.
    fn by_contract(self, node: Node, target: Target, arguments: list[Term]) -> Result[Option[Term], Gap]:
        let routine = target.routine
        let name = routine.name
        let is_lemma = routine.proof_only
        let called = self.program.source_of(target)
        if self.unrun and not is_lemma:
            try self.rest_on(called, node)
        if not is_lemma and self.program.may_not_end(target):
            if self.in_clause():
                return Err(gap_at(node, `'{name}' in a condition, which may not end`))
            self.partial := true
        if not is_lemma:
            for check in self.watching:
                check.uses.add(called)
            self.uses.add(called)
        let around_call = self.site
        let direct = (around_call is Node and node_site(around_call) == node_site(node) and
                      self.is_code_of_function() and not self.unrun)
        let again = self.calls_again(target)
        let around = self.site
        let site = around is Node ? around : node
        let entries: list[NamedTerm] = []
        let frame = self.frame
        self.enter(target, arguments)
        self.open.append(called)
        self.open_names.append(name)
        let returned: Option[Term] = None
        let asked = self.script.lines.len()
        let ensures: list[Node] = []
        let measure: Option[Node] = None
        let measured: Option[Term] = None
        # A call that is proven runs the function without its `requires`, and a recursive one without the test
        # that its measure got smaller.
        let call_site = arithmetic_proof_site(node.token, 'call', name)
        let tested: list[Node] = []
        for part in routine.body:
            if (part.kind == 'ContractClause' and not always_true(part) and
                    (part.value == 'requires' or again and part.value == 'decreases')):
                tested.append(part)
        for part in routine.body:
            if part.kind != 'ContractClause' or always_true(part):
                continue
            if part.value == 'requires':
                let watched = self.watch_call(direct, call_site, tested, target)
                try self.check_clause(part, site)
                self.unwatch(watched)
                asked := self.script.lines.len()
            else if part.value == 'ensures':
                ensures.append(part)
            else if part.value == 'decreases':
                measure := part
        if not self.has_contract(routine):
            returned := try self.result_of(node, target, arguments)
        else:
            # A lemma that calls itself takes its own contract; `doubt` says when that gives no fact.
            let subject = self.subject_target
            if is_lemma and (subject is not Target or self.program.source_of(subject) != called):
                try self.rest_on(called, node)
            if measure is Node:
                let watched = again and self.watch_call(direct, call_site, tested, target)
                let trusting = self.trusting
                self.trusting := true
                let found = self.measure_value(measure)
                self.trusting := trusting
                let value = try found
                if again:
                    # The function itself shows that its measure does not stop the program.
                    let entry = self.defining ? self.defined_measure : self.entry_measure
                    if entry is Term:
                        let smaller = self.script.compare('<', value, entry).text
                        let tick = '`'
                        let text = `the value of {tick}{self.clause_text(measure)}{tick} gets smaller in this call`
                        self.oblige(smaller, text, site)
                        asked := self.script.lines.len()
                self.unwatch(watched)
                let assumed = value
                if again:  # What is assumed reads the measure once more.
                    self.trusting := true
                    let read_again = self.measure_value(measure)
                    self.trusting := trusting
                    assumed := try read_again
                measured := value
                self.assume(self.script.compare('>=', assumed, constant(0, 'int64')).text)
            returned := try self.result_of(node, target, arguments)
            if returned is Term:
                try self.define_result(node, target, returned, arguments, measured)
                self.declare_name('result', returned)
            for part in ensures:
                let holds = try self.trusted_truth(part.children.get(0))
                self.assume(holds)
        let _ = self.open.pop()
        let _ = self.open_names.pop()
        self.frame := frame
        if not is_lemma:  # A proven one contradicts nothing.
            self.check_consistency(`the contract of '{name}'`, site, asked)
        return Ok(returned)

    fn watch_call(self, direct: bool, site: string, clauses: list[Node], target: Target) -> bool:
        if clauses.len() == 0 or not self.watch(direct, site, 'call', clauses):
            return false
        let check = self.checks.get(`{site}{self.copy_mark}`)
        if check is CheckSite:
            check.unit := target.unit
            check.name := target.routine.name
        return true

    # A value of which only the contract is known. A pure function gives the same one for the same arguments.
    fn result_of(self, node: Node, target: Target, arguments: list[Term]) -> Result[Option[Term], Gap]:
        let routine = target.routine
        let returns = routine.return_type
        if not routine.pure or self.program.can_hold_list(target.unit, returns):
            for argument in arguments:
                self.share(argument)
        if not routine.pure:
            try self.forget_shared(node)
        if refinement_storage(returns) == 'none':
            return Ok(None)
        let contents: list[Term] = []
        for argument in arguments:
            contents.append(self.contents(argument, self.cells))
        let source = self.program.source_of(target)
        let key = `{source} {keys_of(contents)}`
        if routine.pure:
            let known = self.memos.get(key)
            if known is Memo:
                let result = self.made_again(known.result, known.contents)
                try self.assume_refinement(returns, result)
                return Ok(result)
        let _ = try self.modelled(returns, node)
        let result = try self.unknown(returns)
        # Later the program can change the lists in it.
        let held = self.contents(result, self.cells)
        let is_stable = self.is_settled(held)
        for argument in contents:
            is_stable := is_stable and self.is_settled(argument)
        if is_stable:
            self.relate(source, contents, result, node)
            self.memos.set(key, Memo(source, contents, result, held))
        self.calls.append(CallShown(routine.name, contents, held, self.path))
        return Ok(result)

    # A pure function gives equal results for equal arguments, which can be written in different ways.
    fn relate(self, source: string, arguments: list[Term], result: Term, node: Node) -> None:
        if self.program.can_hold_list(self.frame.unit, result.kind):
            return
        let others: list[Memo] = []
        for memo in self.memos.values():
            if memo.source == source:
                others.append(memo)
        let first = others.len() > MOST_RELATED ? others.len() - MOST_RELATED : 0
        for index in first..others.len():
            let known = others.get(index)
            let path = self.path
            # Two values of an unknown kind cannot be compared.
            let done = match self.relate_one(arguments, result, known, node):
                Ok(_) => true
                Err(_) => false
            if not done:
                self.path := path

    fn relate_one(self, arguments: list[Term], result: Term, known: Memo, node: Node) -> Result[None, Gap]:
        let same = 'true'
        for index in 0..arguments.len():
            let one = arguments.get(index)
            let other = known.arguments.get(index)
            if same_term(one, other):
                continue
            if self.program.can_hold_list(self.frame.unit, one.kind):
                return Ok(None)  # Two lists are equal only when all their elements are.
            let equal = try self.same_values(one, other, node)
            same := self.script.both(same, equal)
        let found = try self.same_values(result, known.result, node)
        self.state_fact(self.script.either(self.script.negated(same), found))
        return Ok(None)

    # The definition of a function in a specification: what one call of it returns, besides what its contract says.
    fn define_result(self, node: Node, target: Target, returned: Term, arguments: list[Term],
                     measured: Option[Term]) -> Result[None, Gap]:
        if (self.defining or not target.routine.pure or not (self.specifying or self.in_clause()) or
                self.program.can_hold_list(target.unit, returned.kind)):
            return Ok(None)
        for part in nodes_of(target.routine.body):
            if part.kind == 'LoopStatement' or part.kind == 'ForStatement':
                return Ok(None)
        let contents: list[Term] = []
        for argument in arguments:
            contents.append(self.contents(argument, self.cells))
        let key = `{self.program.source_of(target)} {keys_of(contents)} {self.path}`
        if self.defined.contains(key):
            return Ok(None)
        self.defined.add(key)
        self.defining := true
        # The calls of the recursion in the definition pass on a smaller measure than this one.
        self.defined_measure := measured
        self.defined_source := self.program.source_of(target)
        let path = self.path
        let cells = self.cells
        let site = self.site
        let trusting = self.trusting
        let frame = self.frame
        let open = self.open.clone()
        let names = self.open_names.clone()
        let loops = self.loops
        let inside = self.inside
        let done = match self.define_followed(node, target, returned, arguments):
            Ok(_) => true
            Err(_) => false
        if not done:
            self.path := path
            self.cells := cells
            self.site := site
            self.frame := frame
            self.open := open
            self.open_names := names
            self.loops := loops
            self.inside := inside
        self.trusting := trusting
        self.defining := false
        return Ok(None)

    fn define_followed(self, node: Node, target: Target, returned: Term, arguments: list[Term]) -> Result[None, Gap]:
        # The function returned, so nothing in it stopped.
        let trusting = self.trusting
        let unrun = self.unrun
        self.trusting := true
        self.unrun := false
        let frame = self.frame
        # The function is open for its own contract already.
        let source = self.program.source_of(target)
        let open = self.open.clone()
        let _ = self.open.pop()
        let found = self.inline_call(node, target, arguments)
        let result = try found
        self.open := open
        self.frame := frame
        if result is Term:
            let same = try self.same_values(returned, result, node)
            self.assume(same)
        self.trusting := trusting
        self.unrun := unrun
        return Ok(None)
