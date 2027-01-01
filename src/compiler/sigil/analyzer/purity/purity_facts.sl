from purity_cells import AliasRoot, PurityCells, extended_path, part_of

# Named fields replace the heterogeneous tuples in analyzer/purity/facts.py.
# A subject can be a binding key, a parameter name, or a type variable.
export record Fact:
    kind: string
    subject: string = ''
    path: list[string] = []
    method: string = ''
    condition: string = ''
    condition_method: string = ''

export record Cause:
    site: string
    home: string
    line: int64
    column: int64
    text: string
    callee: string = ''
    fact: Fact = Fact { kind: '' }
    help: string = ''
    bound_type: string = ''

export fn not_effect(fact: Fact) -> bool:
    return fact.kind in ['leak', 'escape', 'result', 'late']

fn priority(kind: string) -> int64:
    let order = ['Blocking', 'Console', 'External', 'effect', 'unknown', 'GlobalWrite', 'parameter', 'capture', 'handler']
    for index in 0..order.len():
        if order.get(index) == kind:
            return index
    return order.len()

export fn before(fact: Fact, cause: Cause, other: Fact, reason: Cause) -> bool:
    if cause.line != reason.line:
        return cause.line < reason.line
    if cause.column != reason.column:
        return cause.column < reason.column
    return priority(fact.kind) < priority(other.kind)

export record RootLink:
    left: AliasRoot
    right: AliasRoot

export record ResultRoot:
    path: list[string]
    root: AliasRoot

export record SharedPaths:
    first: list[string]
    other: list[string]

export record ModuleAlias:
    left: string
    right: string

# Keep discovery order independently of the runtime hash map's iteration order.
# Each fact has one primary reason followed by any alternatives for recursive calls.
export class Facts:
    pub found: list[Fact] = []
    pub reasons: list[list[Cause]] = []
    pub links: list[RootLink] = []
    pub result: list[ResultRoot] = []
    pub shared: list[SharedPaths] = []
    pub stores: list[AliasRoot] = []
    pub aliases: list[ModuleAlias] = []

    fn index_of(self, fact: Fact) -> int64:
        for index in 0..self.found.len():
            if self.found.get(index) == fact:
                return index
        return -1

    pub fn add(self, fact: Fact, cause: Cause) -> None:
        let index = self.index_of(fact)
        if index < 0:
            self.found.append(fact)
            self.reasons.append([cause])
            return
        let known = self.reasons.get(index)
        for other in known:
            if other.site == cause.site and other.home == cause.home and other.callee == cause.callee:
                return
        known.append(cause)

    pub fn causes(self, fact: Fact) -> list[Cause]:
        let index = self.index_of(fact)
        if index < 0:
            return []
        return self.reasons.get(index)

    pub fn promised(self, name: string) -> Facts:
        let kept = Facts()
        kept.include_structure(self)
        for index in 0..self.found.len():
            let fact = self.found.get(index)
            if fact.kind in ['bound', 'promise']:
                kept.replace_reasons(Fact { ...fact, kind: 'promise' }, [self.reasons.get(index).get(0)])
        for index in 0..self.found.len():
            let fact = self.found.get(index)
            if (fact.kind == 'result' or fact.kind == 'leak' and fact.condition == '' or
                name == 'new' and fact.kind in ['parameter', 'late'] and fact.subject == 'self'):
                kept.add(fact, self.reasons.get(index).get(0))
        return kept

    pub fn grown(self, other: Facts) -> bool:
        for fact in other.found:
            if not self.found.contains(fact):
                return true
        for link in other.links:
            if not self.links.contains(link):
                return true
        for root in other.result:
            if not self.result.contains(root):
                return true
        for pair in other.shared:
            if not self.shared.contains(pair):
                return true
        for place in other.stores:
            if not self.stores.contains(place):
                return true
        for alias in other.aliases:
            if not self.aliases.contains(alias):
                return true
        return false

    fn replace_reasons(self, fact: Fact, reasons: list[Cause]) -> None:
        let index = self.index_of(fact)
        if index < 0:
            self.found.append(fact)
            self.reasons.append(reasons.clone())
        else:
            let updated = reasons.clone()
            let old = self.reasons.get(index)
            if updated.len() == 1 and old.len() > 1:
                for n in 1..old.len():
                    updated.append(old.get(n))
            self.reasons.set(index, updated)

    fn include_structure(self, other: Facts) -> None:
        for link in other.links:
            if not self.links.contains(link):
                self.links.append(link)
        for root in other.result:
            if not self.result.contains(root):
                self.result.append(root)
        for pair in other.shared:
            if not self.shared.contains(pair):
                self.shared.append(pair)
        for place in other.stores:
            if not self.stores.contains(place):
                self.stores.append(place)
        for alias in other.aliases:
            if not self.aliases.contains(alias):
                self.aliases.append(alias)

    pub fn merged(self, other: Facts) -> Facts:
        let result = Facts()
        for source in [self, other]:
            result.include_structure(source)
            for index in 0..source.found.len():
                result.replace_reasons(source.found.get(index), source.reasons.get(index))
        return result

fn path_before(left: list[string], right: list[string]) -> bool:
    for index in 0..left.len():
        if index == right.len():
            return false
        if left.get(index) != right.get(index):
            return left.get(index) < right.get(index)
    return left.len() < right.len()

export record Place:
    cell: int64
    path: list[string]

export fn places(arena: PurityCells, start: int64) -> list[Place]:
    let first = Place { cell: arena.find(start), path: [] }
    let found = [first]
    let pending = [first]
    loop pending.len() != 0:
        let part = pending.pop() ?? first
        for name, child in arena.get(part.cell).fields:
            let item = Place { cell: arena.find(child), path: extended_path(part.path, name) }
            if not found.contains(item):
                found.append(item)
                pending.append(item)
    return found

# A caller recreates every alias starting at the first path to each cell. Parent
# roots already describe their children, so only newly introduced roots escape.
export fn result_structure(arena: PurityCells, start: int64, roots: map[int64, list[AliasRoot]]) -> Facts:
    let structure = Facts()
    let parts = places(arena, start)
    let known: map[int64, list[AliasRoot]] = {}
    let first: map[int64, list[string]] = {}
    for item in parts:
        if first.get(item.cell) is list[string]:
            let previous = first.get(item.cell, [])
            if path_before(item.path, previous):
                first.set(item.cell, item.path)
            continue
        first.set(item.cell, item.path)
        for name, child in arena.get(item.cell).fields:
            let key = arena.find(child)
            let inner = known.get(key, [])
            for root in roots.get(item.cell, []):
                inner.append(part_of(root, name))
            known.set(key, inner)
    for item in parts:
        let path = first.get(item.cell, [])
        let cut = item.path.len() > 0 and item.path.get(item.path.len() - 1) == '**'
        if item.path == path:
            for root in roots.get(item.cell, []):
                if not known.get(item.cell, []).contains(root):
                    structure.result.append(ResultRoot { path: path, root: root })
            if arena.get(item.cell).whole and not cut:
                structure.shared.append(SharedPaths { first: path, other: [...path, '**'] })
        else:
            structure.shared.append(SharedPaths { first: path, other: item.path })
        if cut:
            structure.shared.append(SharedPaths { first: item.path, other: item.path })
    return structure
