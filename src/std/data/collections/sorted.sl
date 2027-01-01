module std.data.collections.sorted

from std.data.collections.queues import unchanged

# The most and the fewest keys of a node. The root can have fewer.
const MOST: int64 = 64
const LEAST: int64 = 32

fn before[K: Comparable](one: K, other: K) -> bool:
    # `compare` decides when neither is less: they are equal, or one is NaN, which comes last.
    return one < other or (not (other < one) and one.compare(other) < 0)

# The number of keys before `key`: its position, or the one where it belongs
fn place_of[K: Comparable](keys: list[K], key: K) -> int64:
    let low: int64 = 0
    let high = keys.len()
    loop low < high:
        let middle = (low + high) // 2
        if before(keys.get(middle), key):
            low := middle + 1
        else:
            high := middle
    return low

# Take the elements from `start` on out of a list.
fn taken_from[E](values: list[E], start: int64) -> list[E]:
    let taken: list[E] = []
    for index in range(start, values.len()):
        taken.append(values.get(index))
    loop values.len() > start:
        values.pop()
    return taken

fn extend[E](values: list[E], more: list[E]) -> None:
    for value in more:
        values.append(value)

# A node of a B-tree. The child at `index` holds the keys between the ones at `index - 1` and `index`. A leaf has no
# children, and all leaves are at one depth.
@derive(Cloneable)
class Branch[K: Comparable, V]:
    pub keys: list[K] = []
    pub values: list[V] = []
    pub children: list[Branch[K, V]] = []

    pub fn is_leaf(self) -> bool:
        return self.children.len() == 0

    pub fn holds(self, index: int64, key: K) -> bool:
        return index < self.keys.len() and not before(key, self.keys.get(index))

    pub fn entry(self, index: int64) -> Entry[K, V]:
        return (self.keys.get(index), self.values.get(index))

    pub fn entries(self) -> list[Entry[K, V]]:
        let found: list[Entry[K, V]] = []
        for index in range(self.keys.len()):
            found.append(self.entry(index))
        return found

    # Return whether the key is new. The caller splits this node when it has too many keys after that.
    pub fn put(self, key: K, value: V) -> bool:
        let index = place_of(self.keys, key)
        if self.holds(index, key):
            self.values.set(index, value)
            return false
        if self.is_leaf():
            self.keys.insert(index, key)
            self.values.insert(index, value)
            return true
        let child = self.children.get(index)
        let is_new = child.put(key, value)
        if child.keys.len() > MOST:
            self.split(index)
        return is_new

    # Move the second half of a child to a new one after it, and the key between them to this node.
    pub fn split(self, index: int64) -> None:
        let child = self.children.get(index)
        let next = Branch[K, V]()
        next.keys := taken_from(child.keys, LEAST + 1)
        next.values := taken_from(child.values, LEAST + 1)
        if not child.is_leaf():
            next.children := taken_from(child.children, LEAST + 1)
        self.keys.insert(index, child.keys.remove(LEAST))
        self.values.insert(index, child.values.remove(LEAST))
        self.children.insert(index + 1, next)

    # Take out a key that is here or below, and return its value.
    pub fn take(self, key: K) -> V:
        let index = place_of(self.keys, key)
        if self.is_leaf():
            self.keys.remove(index)
            return self.values.remove(index)
        let child = self.children.get(index)
        if not self.holds(index, key):
            let taken = child.take(key)
            self.fill(index)
            return taken
        # The key before it takes its place. No Entry moves them, because that would keep a copy of the value.
        let value = self.values.get(index)
        let leaf = child.end(false)
        let last = leaf.keys.len() - 1
        self.keys.set(index, leaf.keys.get(last))
        self.values.set(index, leaf.values.get(last))
        child.take(leaf.keys.get(last))
        self.fill(index)
        return value

    # The leaf with the first key, or with the last one
    pub fn end(self, first: bool) -> Branch[K, V]:
        return self.is_leaf() ? self : self.children.get(first ? 0 : self.keys.len()).end(first)

    # The node that holds the key, or the leaf where the search for it ends
    pub fn holder(self, key: K) -> Branch[K, V]:
        let index = place_of(self.keys, key)
        return self.is_leaf() or self.holds(index, key) ? self : self.children.get(index).holder(key)

    # Give a child that lost a key one of a child next to it, or make one of both.
    fn fill(self, index: int64) -> None:
        let child = self.children.get(index)
        if child.keys.len() >= LEAST:
            return
        if index > 0 and self.children.get(index - 1).keys.len() > LEAST:
            let left = self.children.get(index - 1)
            let last = left.keys.len() - 1
            child.keys.insert(0, self.keys.get(index - 1))
            child.values.insert(0, self.values.get(index - 1))
            self.keys.set(index - 1, left.keys.remove(last))
            self.values.set(index - 1, left.values.remove(last))
            if not left.is_leaf():
                child.children.insert(0, left.children.remove(last + 1))
        else if index < self.keys.len() and self.children.get(index + 1).keys.len() > LEAST:
            let right = self.children.get(index + 1)
            child.keys.append(self.keys.get(index))
            child.values.append(self.values.get(index))
            self.keys.set(index, right.keys.remove(0))
            self.values.set(index, right.values.remove(0))
            if not right.is_leaf():
                child.children.append(right.children.remove(0))
        else:
            self.join(index > 0 ? index - 1 : index)

    fn join(self, index: int64) -> None:
        let left = self.children.get(index)
        let right = self.children.remove(index + 1)
        left.keys.append(self.keys.remove(index))
        left.values.append(self.values.remove(index))
        extend(left.keys, right.keys)
        extend(left.values, right.values)
        extend(left.children, right.children)

    # Add a key of another node, and its value.
    fn append(self, node: Branch[K, V], index: int64) -> None:
        self.keys.append(node.keys.get(index))
        self.values.append(node.values.get(index))

    # Add the entries from `start` on to `into`, as long as `within` takes them.
    pub fn collect_into(self, start: K, within: Callable[K, bool], into: list[Entry[K, V]]) -> bool:
        for index in range(place_of(self.keys, start), self.keys.len()):
            if not self.is_leaf() and not self.children.get(index).collect_into(start, within, into):
                return false
            if not within(self.keys.get(index)):
                return false
            into.append((self.keys.get(index), self.values.get(index)))
        return self.is_leaf() or self.children.get(self.keys.len()).collect_into(start, within, into)

    pub fn collect_all(self, found: Branch[K, V]) -> None:
        for index in range(self.keys.len()):
            if not self.is_leaf():
                self.children.get(index).collect_all(found)
            found.append(self, index)
        if not self.is_leaf():
            self.children.get(self.keys.len()).collect_all(found)

fn keys_of[K, V](entries: list[Entry[K, V]]) -> list[K]:
    let keys: list[K] = []
    for entry in entries:
        keys.append(entry.key)
    return keys

@derive(Cloneable)
export class SortedMap[K: Comparable, V]:
    size: int64 = 0
    root: Branch[K, V] = Branch[K, V]()
    changes: int64 = 0

    fn new(items: map[K, V] = {}):
        for key, value in items:
            self.set(key, value)

    pub static fn default() -> SortedMap[K, V]:
        return SortedMap[K, V]()

    pub fn len(self) -> int64:
        return self.size

    pub fn contains(self, key: K) -> bool:
        let node = self.root.holder(key)
        return node.holds(place_of(node.keys, key), key)

    pub fn get(self, key: K) -> Option[V]:
        let node = self.root.holder(key)
        let index = place_of(node.keys, key)
        return node.holds(index, key) ? node.values.get(index) : None

    # The compiler calls it for `get(key, fallback)`.
    fn get_or(self, key: K, fallback: V) -> V:
        let node = self.root.holder(key)
        let index = place_of(node.keys, key)
        return node.holds(index, key) ? node.values.get(index) : fallback

    pub fn set(self, key: K, value: V) -> None:
        self.changes := self.changes + 1
        if self.root.put(key, value):
            self.size := self.size + 1
        if self.root.keys.len() > MOST:
            let top = Branch[K, V]()
            top.children.append(self.root)
            top.split(0)
            self.root := top

    # Add a key that is not in the map, in one descent, and return whether it was new. The value of an equal key
    # stands, which is what SortedSet needs.
    fn set_new(self, key: K, value: V) -> bool:
        let added = self.root.put(key, value)
        if added:
            self.changes := self.changes + 1
            self.size := self.size + 1
            if self.root.keys.len() > MOST:
                let top = Branch[K, V]()
                top.children.append(self.root)
                top.split(0)
                self.root := top
        return added

    pub fn remove(self, key: K) -> Option[V]:
        if key not in self:
            return None
        self.changes := self.changes + 1
        self.size := self.size - 1
        let value = self.root.take(key)
        if self.root.keys.len() == 0 and not self.root.is_leaf():
            self.root := self.root.children.get(0)
        return value

    pub fn first(self) -> Option[Entry[K, V]]:
        return self.size == 0 ? None : self.root.end(true).entry(0)

    pub fn last(self) -> Option[Entry[K, V]]:
        let leaf = self.root.end(false)
        return self.size == 0 ? None : leaf.entry(leaf.keys.len() - 1)

    pub fn pop_first(self) -> Option[Entry[K, V]]:
        return self.size == 0 ? None : self.take(self.root.end(true).keys.get(0))

    pub fn pop(self) -> Option[Entry[K, V]]:
        let keys = self.root.end(false).keys
        return self.size == 0 ? None : self.take(keys.get(keys.len() - 1))

    fn take(self, key: K) -> Option[Entry[K, V]]:
        return match self.remove(key):
            None => None
            value: V => (key, value)

    pub fn between(self, start: K, end: K) -> list[Entry[K, V]]:
        let found: list[Entry[K, V]] = []
        self.root.collect_into(start, lambda key => before(key, end), found)
        return found

    # The compiler takes it only for keys that are a string, so the text of a key is the key.
    pub fn starting_with(self, prefix: K) -> list[Entry[K, V]]:
        let found: list[Entry[K, V]] = []
        let text = `{prefix}`
        self.root.collect_into(prefix, lambda key => `{key}`.starts_with(text), found)
        return found

    pub fn clear(self) -> None:
        self.changes := self.changes + 1
        self.size := 0
        self.root := Branch[K, V]()

    pub fn equals(self, other: SortedMap[K, V]) -> bool:
        return self.size == other.size and self.keys() == other.keys() and self.values() == other.values()

    # All entries, in one node
    fn all_entries(self) -> Branch[K, V]:
        let found = Branch[K, V]()
        self.root.collect_all(found)
        return found

    pub fn keys(self) -> list[K]:
        return self.all_entries().keys

    pub fn values(self) -> list[V]:
        return self.all_entries().values

    pub fn to_list(self) -> list[Entry[K, V]]:
        return self.all_entries().entries()

    pub fn to_map(self) -> map[K, V]:
        let found = self.all_entries()
        let entries: map[K, V] = {}
        for index, key in found.keys:
            entries.set(key, found.values.get(index))
        return entries

    # reversed(map): from the last key to the first.
    pub fn reversed(self) -> Iterator[Entry[K, V]]:
        let changes = self.changes
        # The nodes from the root to the next entry, and the index of the next key of each one
        let nodes: list[Branch[K, V]] = []
        let places: list[int64] = []
        descend_last(nodes, places, self.root)
        loop nodes.len() > 0:
            let last = nodes.len() - 1
            let node = nodes.get(last)
            let index = places.get(last)
            if index < 0:
                nodes.pop()
                places.pop()
            else:
                places.set(last, index - 1)
                yield node.entry(index)
                try unchanged(self.changes == changes)
                if not node.is_leaf():
                    descend_last(nodes, places, node.children.get(index))

    # The text of the entries in key order, as for a map.
    pub fn to_string(self) -> string:
        let parts: list[string] = []
        let found = self.all_entries()
        for index, key in found.keys:
            parts.append(`{shown(key)}: {shown(found.values.get(index))}`)
        # The brackets of the text of the list give way to braces. `join` would keep `Branch.join` in every program.
        let text = `{parts}`
        return `\{{text.slice(1, text.len() - 1)}}`

    pub fn iter(self) -> Iterator[Entry[K, V]]:
        let changes = self.changes
        # The nodes from the root to the next entry, and the index of the next key of each one
        let nodes: list[Branch[K, V]] = []
        let places: list[int64] = []
        descend(nodes, places, self.root)
        loop nodes.len() > 0:
            let last = nodes.len() - 1
            let node = nodes.get(last)
            let index = places.get(last)
            if index == node.keys.len():
                nodes.pop()
                places.pop()
            else:
                places.set(last, index + 1)
                yield node.entry(index)
                try unchanged(self.changes == changes)
                if not node.is_leaf():
                    descend(nodes, places, node.children.get(index + 1))

# Add the nodes on the way to the first key below `node`.
fn descend[K: Comparable, V](nodes: list[Branch[K, V]], places: list[int64], node: Branch[K, V]) -> None:
    nodes.append(node)
    places.append(0)
    if not node.is_leaf():
        descend(nodes, places, node.children.get(0))

@derive(Cloneable)
export class SortedSet[T: Comparable]:
    entries: SortedMap[T, bool] = SortedMap[T, bool]()

    fn new(items: set[T] = {}):
        for item in items:
            self.add(item)

    pub static fn default() -> SortedSet[T]:
        return SortedSet[T]()

    pub fn len(self) -> int64:
        return self.entries.len()

    pub fn contains(self, value: T) -> bool:
        return value in self.entries

    # Whether the value is new, as for a set. One descent, not a membership test and then a set.
    pub fn add(self, value: T) -> bool:
        return self.entries.set_new(value, true)

    pub fn remove(self, value: T) -> bool:
        return self.entries.remove(value) is not None

    pub fn first(self) -> Option[T]:
        return self.entries.first()?.key

    pub fn last(self) -> Option[T]:
        return self.entries.last()?.key

    pub fn pop_first(self) -> Option[T]:
        return self.entries.pop_first()?.key

    pub fn pop(self) -> Option[T]:
        return self.entries.pop()?.key

    pub fn between(self, start: T, end: T) -> list[T]:
        return keys_of(self.entries.between(start, end))

    # As for a SortedMap, only for strings
    pub fn starting_with(self, prefix: T) -> list[T]:
        return keys_of(self.entries.starting_with(prefix))

    pub fn clear(self) -> None:
        self.entries.clear()

    pub fn equals(self, other: SortedSet[T]) -> bool:
        return self.to_list() == other.to_list()

    pub fn to_list(self) -> list[T]:
        return self.entries.keys()

    # reversed(set): from the last value to the first.
    pub fn reversed(self) -> Iterator[T]:
        for entry in self.entries.reversed():
            yield entry.key

    # The text of the values in their order, as for a set.
    pub fn to_string(self) -> string:
        return `{self.to_list()}`

    pub fn iter(self) -> Iterator[T]:
        for entry in self.entries.iter():
            yield entry.key

# Add the nodes on the way to the last key below `node`.
fn descend_last[K: Comparable, V](nodes: list[Branch[K, V]], places: list[int64], node: Branch[K, V]) -> None:
    nodes.append(node)
    places.append(node.keys.len() - 1)
    if not node.is_leaf():
        descend_last(nodes, places, node.children.get(node.keys.len()))

# The text of a value inside a collection. A `to_string` that performs an effect cannot run here, and the text of a
# list already shows the name of the class for such a value.
fn shown[E](value: E) -> string:
    let text = `{[value]}`
    return text.slice(1, text.len() - 1)
