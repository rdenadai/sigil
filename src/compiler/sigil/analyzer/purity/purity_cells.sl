# The union-find and bounded paths of analyzer/purity/cells.py. Cell IDs
# keep cycles in the analyzed program out of the compiler's ownership graph.
# A negative ID represents a value without mutable storage.

export record AliasRoot:
    kind: string
    owner: string
    frame: int64 = -1
    path: list[string] = []

export fn extended_path(path: list[string], name: string) -> list[string]:
    if path.len() > 0 and path.get(path.len() - 1) == '**':
        return path
    let cut = path.len() >= 6 or name != '*' and path.contains(name)
    return [...path, cut ? '**' : name]

export fn part_of(root: AliasRoot, name: string) -> AliasRoot:
    return AliasRoot { ...root, path: extended_path(root.path, name) }

export fn above(root: AliasRoot) -> AliasRoot:
    let prefix: list[string] = []
    if root.path.len() > 0:
        for index in 0..root.path.len() - 1:
            prefix.append(root.path.get(index))
    return AliasRoot { ...root, path: prefix }

fn reachable_root(root: AliasRoot) -> bool:
    return root.path.len() > 0 and root.path.get(root.path.len() - 1) == '**'

export fn below(root: AliasRoot) -> AliasRoot:
    return reachable_root(root) ? root : AliasRoot { ...root, path: [...root.path, '**'] }

fn with_everything(roots: list[AliasRoot]) -> list[AliasRoot]:
    let all_parts: list[AliasRoot] = []
    for root in roots:
        let inner = below(root)
        if not all_parts.contains(inner):
            all_parts.append(inner)
    let kept: list[AliasRoot] = []
    for root in [...roots, ...all_parts]:
        let prefix: list[string] = []
        let included = false
        for name in root.path:
            if name == '**':
                break
            if all_parts.contains(AliasRoot { ...root, path: [...prefix, '**'] }):
                included := true
                break
            prefix.append(name)
        if not included and not kept.contains(root):
            kept.append(root)
    return kept

export class AliasCell:
    pub joined: int64 = -1
    pub fields: map[string, int64] = {}
    pub roots: list[AliasRoot] = []
    pub functions: set[string] = {}
    pub opaque: bool = false
    pub lent: bool = false
    pub fresh: int64 = -1
    pub folded: bool = false
    pub constant: bool = false
    pub whole: bool = false

export class PurityCells:
    pub changes: int64 = 0
    cells: list[AliasCell] = []

    pub fn make(self, roots: list[AliasRoot] = [], opaque: bool = false, fresh: int64 = -1) -> int64:
        let cell = AliasCell()
        cell.opaque := opaque
        cell.fresh := fresh
        for root in roots:
            if not cell.roots.contains(root):
                cell.roots.append(root)
            cell.whole := cell.whole or reachable_root(root)
        if cell.whole:
            cell.roots := with_everything(cell.roots)
        let index = self.cells.len()
        self.cells.append(cell)
        return index

    pub fn of_function(self, name: string) -> int64:
        let index = self.make()
        let cell = self.cells.get(index)
        cell.constant := true
        cell.functions.add(name)
        return index

    pub fn stored(self, index: int64) -> int64:
        if index < 0 or not self.cells.get(index).constant:
            return index
        let copy = self.make()
        let target = self.cells.get(copy)
        target.functions := self.cells.get(index).functions.clone()
        return copy

    pub fn find(self, index: int64) -> int64:
        if index < 0:
            return index
        let root = index
        loop self.cells.get(root).joined >= 0:
            root := self.cells.get(root).joined
        let cursor = index
        loop cursor != root:
            let cell = self.cells.get(cursor)
            cursor := cell.joined
            cell.joined := root
        return root

    pub fn get(self, index: int64) -> AliasCell:
        return self.cells.get(self.find(index))

    pub fn exposed(self, index: int64) -> bool:
        let cell = self.get(index)
        if cell.opaque:
            return true
        for root in cell.roots:
            if root.kind != 'module':
                return true
        return false

    pub fn open_value(self, index: int64) -> bool:
        return self.exposed(index) or self.get(index).functions.len() == 0

    fn child(self, cell: AliasCell, name: string) -> int64:
        let roots: list[AliasRoot] = []
        for root in cell.roots:
            roots.append(part_of(root, name))
        let index = self.make(roots, cell.opaque, cell.fresh)
        cell.fields.set(name, index)
        return index

    pub fn field(self, index: int64, name: string) -> int64:
        if index < 0:
            return index
        let cell = self.get(index)
        if cell.constant or cell.whole:
            return self.find(index)
        if name == '*' and cell.fields.get(name) is None and cell.fields.len() > 0:
            let element = self.child(cell, name)
            let parts = cell.fields.values()
            cell.fields := {'*': element}
            for part in parts:
                let _ = self.join(self.get(index).fields.get('*', index), part)
            cell := self.get(index)
            if cell.whole:
                return self.find(index)
        let known = cell.fields.get(name, cell.fields.get('*', -1))
        if known >= 0:
            return self.find(known)
        self.changes += 1
        return self.child(cell, name)

    fn folds(self, left: AliasCell, right: AliasCell, name: string) -> bool:
        if left.fields.get(name) is int64 and right.fields.get(name) is int64:
            return false
        let missing = left.fields.get(name) is None ? left : right
        let roots = [...left.roots, ...right.roots]
        for root in roots:
            if root.kind != roots.get(0).kind or root.owner != roots.get(0).owner or root.frame != roots.get(0).frame:
                return false
        for root in missing.roots:
            if reachable_root(part_of(root, name)):
                return true
        return false

    fn make_whole(self, cell: AliasCell) -> list[int64]:
        self.changes += 1
        cell.whole := true
        cell.roots := with_everything(cell.roots)
        let parts = cell.fields.values()
        cell.fields := {}
        return parts

    pub fn collapse(self, index: int64) -> int64:
        let cell = self.get(index)
        if not cell.constant and not cell.whole:
            for part in self.make_whole(cell):
                let _ = self.join(index, part)
        return self.find(index)

    pub fn everything_below(self, index: int64) -> int64:
        let part = self.collapse(self.field(index, '*'))
        let cell = self.get(part)
        if not cell.constant:
            let roots = cell.roots.clone()
            for root in self.get(index).roots:
                roots.append(below(root))
            cell.roots := with_everything(roots)
        return part

    pub fn walk(self, index: int64, path: list[string]) -> int64:
        let current = self.find(index)
        for name in path:
            if current < 0:
                return current
            current := name == '**' ? self.everything_below(current) : self.field(current, name)
        return current

    pub fn reachable(self, start: int64, captured: bool = true) -> list[int64]:
        let seen: set[int64] = {}
        let result: list[int64] = []
        let pending = [start]
        loop pending.len() != 0:
            let next_id = self.find(pending.pop() ?? -1)
            if next_id < 0 or not seen.add(next_id):
                continue
            result.append(next_id)
            for name, child in self.get(next_id).fields:
                if captured or not name.starts_with('^'):
                    pending.append(child)
        return result

    pub fn join(self, first: int64, second: int64) -> int64:
        if first < 0 or second < 0:
            return first < 0 ? second : first
        if self.get(first).constant or self.get(second).constant:
            let source = self.get(first).constant ? first : second
            let other = source == first ? second : first
            let target = self.find(self.stored(other))
            let cell = self.get(target)
            let size = cell.functions.len()
            for name in self.get(source).functions:
                cell.functions.add(name)
            if cell.functions.len() != size:
                self.changes += 1
            return target
        let pending = [(first, second)]
        loop pending.len() > 0:
            let (a, b) = pending.pop() ?? (first, second)
            let x = self.find(a)
            let y = self.find(b)
            if x == y:
                continue
            let left = self.get(x)
            let right = self.get(y)
            if left.whole or right.whole:
                for side in [x, y]:
                    for child in self.make_whole(self.get(side)):
                        pending.append((side, child))
            else if left.fields.get('*') is int64 or right.fields.get('*') is int64:
                for side in [x, y]:
                    if self.get(side).fields.len() > 0:
                        let _ = self.field(side, '*')
                left := self.get(x)
                right := self.get(y)
            let names: set[string] = {}
            for name in [...left.fields.keys(), ...right.fields.keys()]:
                if not names.add(name):
                    continue
                if ((left.fields.get(name) is int64 or left.roots.len() != 0) and
                    (right.fields.get(name) is int64 or right.roots.len() != 0)):
                    if self.folds(left, right, name):
                        left.folded := true
                    else:
                        pending.append((self.field(x, name), self.field(y, name)))
            x := self.find(x)
            y := self.find(y)
            if x == y:
                continue
            self.changes += 1
            left := self.get(x)
            right := self.get(y)
            right.joined := x
            for name, child in right.fields:
                if left.fields.get(name) is None:
                    left.fields.set(name, child)
            for root in right.roots:
                if not left.roots.contains(root):
                    left.roots.append(root)
            for function_name in right.functions:
                left.functions.add(function_name)
            left.opaque := left.opaque or right.opaque
            left.lent := left.lent or right.lent
            left.folded := left.folded or right.folded
            if left.fresh != right.fresh:
                left.fresh := -1
            left.whole := left.whole or right.whole
            if left.whole:
                left.roots := with_everything(left.roots)
            else if left.roots.len() > 12:
                for part in self.make_whole(left):
                    pending.append((x, part))
        return self.find(first)
