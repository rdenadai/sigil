from purity_cells import AliasRoot, PurityCells, above, below
from purity_facts import Cause, Fact, Facts, ModuleAlias, RootLink, places, result_structure

export record Change:
    cell: int64
    cause: Cause
    below: bool = false
    late: bool = false
    conditional: bool = false
    holders: list[int64] = []
    stores: bool = true
    early: bool = false

export record Leak:
    cell: int64
    cause: Cause
    condition: string = ''
    method: string = ''

export class LocalCall:
    pub callee: int64
    pub arguments: map[string, int64]
    pub site: Cause
    pub bindings: map[string, string] = {}
    pub recursive: bool = false
    pub created: bool = false
    pub covered_effects: set[string] = {}
    pub late: bool = false
    pub applied: list[Fact] = []
    pub captured: set[string] = {}
    pub result: int64 = -1
    pub structure: Option[Facts] = None

    fn new(callee: int64, arguments: map[string, int64], site: Cause):
        self.callee = callee
        self.arguments = arguments
        self.site = site

export class Frame:
    pub index: int64
    pub name: string
    pub declared_pure: bool = false
    pub required_effects: list[string] = []
    pub capture_floor: int64 = -1
    pub asynchronous: bool = false
    pub facts: Facts = Facts()
    pub parameters: map[string, int64] = {}
    pub scope: map[string, int64] = {}
    pub rooted: list[int64] = []
    pub defaults: map[string, int64] = {}
    pub returns: list[int64] = []
    pub yielded: int64 = -1
    pub again: int64 = -1
    pub done: bool = false
    pub writes: list[Change] = []
    pub leaks: list[Leak] = []
    pub local_calls: list[LocalCall] = []
    pub captured: list[int64] = []
    pub captured_writes: map[string, Change] = {}
    pub settled_writes: int64 = 0
    pub settled_leaks: int64 = 0
    pub changed: set[int64] = {}
    pub late: map[string, Cause] = {}
    pub reaches_out: bool = false
    pub around: int64 = -1

    fn new(index: int64, name: string):
        self.index = index
        self.name = name

    pub fn results(self, arena: PurityCells) -> list[int64]:
        let cells: list[int64] = []
        for cell in [...self.returns, self.yielded]:
            let key = arena.find(cell)
            if key >= 0 and not cells.contains(key):
                cells.append(key)
        if cells.len() > 16:
            for index in 1..cells.len():
                let _ = arena.join(cells.get(0), cells.get(index))
            return [arena.find(cells.get(0))]
        return cells

    pub fn keep(self, root: AliasRoot) -> Option[AliasRoot]:
        if root.kind != 'parameter':
            return root
        if root.frame != self.index:
            return None
        return AliasRoot { ...root, frame: -1 }

fn is_below(path: list[string]) -> bool:
    return path.len() > 0 and path.get(path.len() - 1) == '**'

fn order_roots(roots: list[AliasRoot]) -> list[AliasRoot]:
    let sorted: list[AliasRoot] = []
    let names: list[string] = []
    for root in roots:
        let suffix = ','.join(root.path)
        let key = `{root.kind}:{root.frame}:{root.owner}:{suffix}`
        let index: int64 = 0
        loop index < names.len() and names.get(index) < key:
            index += 1
        names.insert(index, key)
        sorted.insert(index, root)
    return sorted

# A single arena holds the values of an entire body, including nested functions.
# An assignment can change which aliases an earlier statement reached. Delay
# classifying writes until every statement and local function has been scanned.
export class Frames:
    pub arena: PurityCells = PurityCells()
    pub frames: list[Frame] = []
    pub functions: map[string, int64] = {}
    pub external: map[string, Facts] = {}
    pub variables: map[string, string] = {}
    pub rooted: list[int64] = []
    pub step: int64 = 0
    pub late: bool = false
    pub has_closures: bool = false

    pub fn create(self, name: string) -> Frame:
        let frame = Frame(self.frames.len(), name)
        self.frames.append(frame)
        return frame

    pub fn reachable(self, starts: list[int64]) -> list[int64]:
        let seen: set[int64] = {}
        let cells: list[int64] = []
        let pending = starts.clone()
        loop pending.len() > 0:
            let part = self.arena.find(pending.pop() ?? -1)
            if part >= 0 and seen.add(part):
                cells.append(part)
                for child in self.arena.get(part).fields.values():
                    pending.append(child)
        return cells

    pub fn roots_of(self, cell: int64) -> list[AliasRoot]:
        let current = self.arena.get(cell)
        let roots = current.roots.clone()
        let pending: list[string] = []
        for name in current.functions:
            pending.append(name)
        let seen: set[string] = {}
        loop pending.len() > 0:
            let target = pending.pop() ?? ''
            if not seen.add(target):
                continue
            let local_index = self.functions.get(target)
            if local_index is int64:
                let results = self.frames.get(local_index).results(self.arena)
                for part in self.reachable(results):
                    let item = self.arena.get(part)
                    for root in item.roots:
                        if root.kind != 'parameter' and not roots.contains(root):
                            roots.append(root)
                    for function_name in item.functions:
                        pending.append(function_name)
            else:
                let unit = self.external.get(target)
                if unit is Facts:
                    for pair in unit.result:
                        if pair.root.kind != 'parameter' and not roots.contains(pair.root):
                            roots.append(pair.root)
        return roots

    pub fn write(self, frame: Frame, cell: int64, cause: Cause, path: list[string] = [],
                 stores: bool = true, given: bool = true) -> None:
        if cell < 0:
            return
        let all_parts = is_below(path)
        let current = cell
        let holders: list[int64] = []
        for name in path:
            if not given:
                holders.append(current)
            if name != '**':
                current := self.arena.field(current, name)
        let late = self.late or not given
        let early = not (late or all_parts or self.has_closures) and self.arena.get(current).fresh == self.step
        frame.writes.append(Change { cell: current, cause: cause, below: all_parts, late: late, conditional: not given,
                                     holders: holders, stores: stores, early: early })

    pub fn leak(self, frame: Frame, cells: list[int64], cause: Cause, condition: string = '', method: string = '') -> None:
        for cell in cells:
            if cell >= 0:
                frame.leaks.append(Leak { cell: cell, cause: cause, condition: condition, method: method })

    fn parts(self, change: Change) -> list[int64]:
        let part = self.arena.find(change.cell)
        if not change.below or self.arena.get(part).whole:
            return [part]
        return self.reachable(self.arena.get(part).fields.values())

    fn classify_leak(self, frame: Frame, root: AliasRoot, leak: Leak, owners: list[int64]) -> None:
        if root.kind == 'module':
            frame.facts.add(Fact { kind: 'escape', subject: root.owner }, leak.cause)
        else if root.kind == 'parameter':
            let owner = self.frames.get(root.frame)
            owner.facts.add(Fact { kind: 'leak', subject: root.owner, path: root.path,
                                   condition: leak.condition, condition_method: leak.method }, leak.cause)
            owners.append(root.frame)

    fn classify_root(self, frame: Frame, root: AliasRoot, change: Change, counts: bool,
                     late: bool, owners: list[int64]) -> None:
        let cause = change.cause
        frame.reaches_out := frame.reaches_out or counts
        if root.kind == 'parameter' and (late or frame.asynchronous):
            self.frames.get(root.frame).facts.add(Fact { kind: 'late', subject: root.owner, path: root.path }, cause)
        if not counts:
            return
        if root.kind == 'module':
            if cause.callee == '':
                let variable = self.variables.get(root.owner, root.owner)
                cause := Cause { ...cause, text: `changes the {variable}` }
            frame.facts.add(Fact { kind: 'GlobalWrite', subject: root.owner }, cause)
        else if root.kind == 'outside':
            frame.facts.add(Fact { kind: 'handler' }, cause)
        else if frame.keep(root) is AliasRoot:
            frame.facts.add(Fact { kind: 'parameter', subject: root.owner, path: root.path }, cause)
        else:
            let owner = self.frames.get(root.frame)
            owner.reaches_out := true
            for value in frame.changed:
                owner.changed.add(value)
            self.classify_leak(frame, root, Leak { cell: change.cell, cause: cause }, owners)

    fn classify(self, frame: Frame, change: Change, captured: list[int64], owners: list[int64],
                counts: bool = true, holders: list[int64] = []) -> None:
        let late = change.late or frame.yielded >= 0
        let roots: list[AliasRoot] = []
        for part in self.parts(change):
            for root in self.roots_of(part):
                if not roots.contains(root):
                    roots.append(root)
            if counts and change.stores and not change.conditional:
                frame.changed.add(part)
            if late and frame.late.get(`{part}`) is None:
                frame.late.set(`{part}`, change.cause)
            if captured.contains(part):
                if counts:
                    frame.facts.add(Fact { kind: 'capture' }, change.cause)
                let later = late or frame.asynchronous
                frame.captured_writes.set(`{part}:{later}:{counts}`,
                    Change { ...change, cell: part, below: false, late: later, conditional: not counts, holders: holders })
        if change.early and frame.yielded < 0:
            return
        if change.below:
            let whole = self.arena.find(change.cell)
            for root in self.arena.get(whole).roots:
                let inner = below(root)
                if not roots.contains(inner):
                    roots.append(inner)
            if late and frame.late.get(`{whole}:below`) is None:
                frame.late.set(`{whole}:below`, change.cause)
        for root in order_roots(roots):
            self.classify_root(frame, root, change, counts, late, owners)

    fn export_late_changes(self, frame: Frame) -> None:
        if frame.late.len() == 0:
            return
        for start in frame.results(self.arena):
            for item in places(self.arena, start):
                let cause = frame.late.get(`{item.cell}`)
                if cause is Cause:
                    frame.facts.add(Fact { kind: 'result', path: item.path }, cause)
                let deeper = frame.late.get(`{item.cell}:below`)
                if deeper is Cause:
                    let path = is_below(item.path) ? item.path : [...item.path, '**']
                    frame.facts.add(Fact { kind: 'result', path: path }, deeper)

    pub fn settle(self, frame: Frame) -> list[int64]:
        let writes = frame.settled_writes
        let leaks = frame.settled_leaks
        frame.settled_writes := frame.writes.len()
        frame.settled_leaks := frame.leaks.len()
        let owners: list[int64] = []
        if frame.writes.len() > 0:
            let captured = self.reachable(frame.captured)
            for index in writes..frame.writes.len():
                let change = frame.writes.get(index)
                if not change.conditional:
                    self.classify(frame, change, captured, owners)
            for change in frame.writes:
                if change.conditional:
                    let reached = change.holders.clone()
                    if change.below or self.arena.get(change.cell).whole:
                        for part in self.parts(change):
                            reached.append(part)
                    let counts = false
                    for cell in reached:
                        if frame.changed.contains(self.arena.find(cell)):
                            counts := true
                            break
                    self.classify(frame, change, captured, owners, counts, counts ? [] : reached)
            self.export_late_changes(frame)
        for index in leaks..frame.leaks.len():
            let leak = frame.leaks.get(index)
            for part in self.arena.reachable(leak.cell):
                for root in self.roots_of(part):
                    self.classify_leak(frame, root, leak, owners)
        return owners

    fn kept(self, frame: Frame, cell: int64) -> list[AliasRoot]:
        let roots: list[AliasRoot] = []
        for root in self.roots_of(cell):
            let kept = frame.keep(root)
            if kept is AliasRoot and not roots.contains(kept):
                roots.append(kept)
        return order_roots(roots)

    pub fn summary(self, frame: Frame) -> Facts:
        let facts = frame.facts.merged(Facts())
        let cells: list[int64] = []
        let filled: set[int64] = {}
        for cell in self.reachable(frame.rooted):
            if frame.reaches_out or self.arena.get(cell).folded:
                cells.append(cell)
                if frame.changed.contains(cell):
                    filled.add(cell)
                    for child in self.arena.get(cell).fields.values():
                        filled.add(self.arena.find(child))
        for cell in cells:
            let kept = self.kept(frame, cell)
            let part = self.arena.get(cell)
            let has_parameter = false
            let roots: list[AliasRoot] = []
            for root in kept:
                if root.kind == 'parameter':
                    has_parameter := true
                if not part.whole or not is_below(root.path) or not kept.contains(above(root)):
                    roots.append(root)
            if not has_parameter:
                continue
            if part.whole and filled.contains(cell):
                for root in roots:
                    let link = RootLink { left: root, right: below(root) }
                    if not facts.links.contains(link):
                        facts.links.append(link)
            for index in 1..roots.len():
                let link = RootLink { left: roots.get(0), right: roots.get(index) }
                if not facts.links.contains(link):
                    facts.links.append(link)
            if part.functions.len() > 0 or part.opaque:
                for root in roots:
                    if root.kind == 'parameter' and root.path.len() > 0 and not facts.stores.contains(root):
                        facts.stores.append(root)
        for cell in frame.results(self.arena):
            let roots: map[int64, list[AliasRoot]] = {}
            for part in self.arena.reachable(cell):
                roots.set(part, self.kept(frame, part))
            facts := facts.merged(result_structure(self.arena, cell, roots))
        return facts

    pub fn module_aliases(self) -> list[ModuleAlias]:
        let aliases: list[ModuleAlias] = []
        for cell in self.reachable(self.rooted):
            let names: list[string] = []
            for root in self.roots_of(cell):
                if root.kind == 'module':
                    names.append(root.owner)
            if names.len() < 2:
                continue
            names.sort()
            for index in 1..names.len():
                let alias = ModuleAlias { left: names.get(0), right: names.get(index) }
                if not aliases.contains(alias):
                    aliases.append(alias)
        return aliases

    pub fn outside(self, root: AliasRoot) -> int64:
        let cell = self.arena.make([root], opaque=true)
        self.rooted.append(cell)
        if root.kind == 'parameter':
            self.frames.get(root.frame).rooted.append(cell)
        return cell

    pub fn root_cell(self, root: AliasRoot, arguments: map[string, int64]) -> int64:
        if root.kind != 'parameter':
            return self.outside(root)
        let cell = arguments.get(root.owner)
        if cell is int64:
            return self.arena.walk(cell, root.path)
        # Missing argument names mean any actual argument can be the one.
        let held: int64 = -1
        for value in arguments.values():
            if value >= 0:
                held := self.arena.join(held, self.arena.collapse(value))
        return held

    pub fn apply_structure(self, facts: Facts, arguments: map[string, int64], result: int64 = -1) -> int64:
        for link in facts.links:
            let _ = self.arena.join(self.root_cell(link.left, arguments), self.root_cell(link.right, arguments))
        for root in facts.stores:
            let cell = self.root_cell(root, arguments)
            if cell >= 0 and not self.arena.get(cell).constant:
                let target = self.arena.get(cell)
                target.opaque := true
        let value = result < 0 ? self.arena.make(opaque=true, fresh=self.step) : result
        for place in facts.result:
            let _ = self.arena.join(self.arena.walk(value, place.path), self.root_cell(place.root, arguments))
        for pair in facts.shared:
            let _ = self.arena.join(self.arena.walk(value, pair.first), self.arena.walk(value, pair.other))
        return value

    pub fn known(self) -> int64:
        let count: int64 = 0
        for frame in self.frames:
            count += frame.facts.found.len()
            if frame.reaches_out:
                count += 1
        return count

    pub fn lend(self) -> None:
        let exposed = self.has_closures
        for frame in self.frames:
            exposed := exposed or frame.yielded >= 0
        if not exposed:
            return
        for frame in self.frames:
            let visible: list[int64] = []
            for cell in frame.results(self.arena):
                let held_value = cell == frame.yielded ? self.arena.field(cell, '*') : cell
                for name, child in self.arena.get(held_value).fields:
                    if not name.starts_with('^'):
                        visible.append(child)
            for child in self.reachable(visible):
                let part = self.arena.get(child)
                if not part.lent:
                    part.lent := true
                    self.arena.changes += 1

    fn join_call(self, call: LocalCall, summaries: map[int64, Facts]) -> None:
        let callee = self.frames.get(call.callee)
        if summaries.get(call.callee) is None:
            summaries.set(call.callee, self.summary(callee))
        let structure = summaries.get(call.callee)
        let previous = call.structure
        if structure is Facts and (previous is not Facts or previous.grown(structure)):
            call.structure := structure
            self.arena.changes += 1
            let _ = self.apply_structure(structure, call.arguments, call.result)
        if callee.captured.len() > 0:
            for cell in callee.results(self.arena):
                let _ = self.arena.join(call.result, cell)
            let captured = self.reachable(callee.captured)
            for cell in self.reachable(callee.rooted):
                if not captured.contains(cell):
                    continue
                for root in self.arena.get(cell).roots:
                    let own = callee.keep(root)
                    if root.kind == 'parameter' and own is AliasRoot:
                        let _ = self.arena.join(self.root_cell(own, call.arguments), cell)

    pub fn join_calls(self) -> None:
        let changes: int64 = -1
        loop changes != self.arena.changes:
            changes := self.arena.changes
            let summaries: map[int64, Facts] = {}
            self.lend()
            for frame in self.frames:
                for call in frame.local_calls:
                    if not call.recursive:
                        self.join_call(call, summaries)

    pub fn apply_effect(self, frame: Frame, fact: Fact, arguments: map[string, int64], cause: Cause,
                        result: int64, created: bool = false) -> None:
        let argument = arguments.get(fact.subject)
        if fact.kind in ['parameter', 'late']:
            if created and fact.subject == 'self' and fact.path.len() == 0:
                return
            if argument is int64:
                self.write(frame, argument, cause, path=fact.path, given=fact.kind == 'parameter')
            else:
                for cell in arguments.values():
                    self.write(frame, cell, cause, given=fact.kind == 'parameter')
                    self.write(frame, cell, cause, path=['**'], given=fact.kind == 'parameter')
        else if fact.kind == 'result':
            self.write(frame, result, cause, path=fact.path, given=false)
        else if fact.kind == 'leak':
            let path: list[string] = []
            for item in fact.path:
                if item != '**':
                    path.append(item)
            let values = argument is int64 ? [self.arena.walk(argument, path)] : arguments.values()
            let why = Cause { ...cause, text: `{cause.text}, which can change it` }
            self.leak(frame, values, why, fact.condition, fact.condition_method)
        else if fact.kind not in ['capture', 'escape']:
            frame.facts.add(fact, cause)

    pub fn apply_local_call(self, frame: Frame, call: LocalCall) -> None:
        let callee = self.frames.get(call.callee)
        let facts = callee.declared_pure ? callee.facts.promised(callee.name) : callee.facts
        self.late := call.late
        let result = call.recursive ? callee.again : call.result
        for fact in facts.found.clone():
            if fact.kind == 'effect' and call.covered_effects.contains(fact.subject):
                continue
            if call.applied.contains(fact):
                continue
            call.applied.append(fact)
            let cause = Cause { ...call.site, fact: fact }
            self.apply_effect(frame, fact, call.arguments, cause, result, created=call.created)
        if not callee.declared_pure:
            for key, change in callee.captured_writes:
                if not call.captured.add(key):
                    continue
                if call.recursive:
                    frame.captured.append(change.cell)
                    frame.settled_writes := 0
                    frame.settled_leaks := 0
                let cause = Cause { ...call.site, fact: Fact { kind: 'capture' } }
                frame.writes.append(Change { ...change, cause: cause, late: change.late or call.late })
        self.late := false

    pub fn settle_all(self) -> None:
        let callers: map[int64, list[int64]] = {}
        let pending: list[int64] = []
        let sizes: map[int64, int64] = {}
        for frame in self.frames:
            frame.settled_writes := 0
            frame.settled_leaks := 0
            frame.changed := {}
            frame.late := {}
            pending.append(frame.index)
            for call in frame.local_calls:
                let users = callers.get(call.callee, [])
                users.append(frame.index)
                callers.set(call.callee, users)
        loop pending.len() > 0:
            let frame = self.frames.get(pending.get(0))
            let _ = pending.remove(0)
            for call in frame.local_calls:
                self.apply_local_call(frame, call)
            for index in [frame.index, ...self.settle(frame)]:
                let changed = self.frames.get(index)
                let size = changed.facts.found.len() + changed.captured_writes.len()
                if size != sizes.get(index, 0):
                    sizes.set(index, size)
                    for caller in callers.get(index, []):
                        if not pending.contains(caller):
                            pending.append(caller)
                    if index != frame.index and not pending.contains(index):
                        pending.append(index)

    pub fn finish(self) -> None:
        self.step += 1
        let changes: int64 = -1
        let known: int64 = -1
        loop changes != self.arena.changes or known != self.known():
            changes := self.arena.changes
            known := self.known()
            self.join_calls()
            self.settle_all()
