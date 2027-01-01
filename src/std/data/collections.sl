module std.data.collections

from std.data.collections.cache import LruCache
from std.data.collections.queues import Deque, PriorityQueue, unchanged
from std.data.collections.sorted import SortedMap, SortedSet

export Deque
export LruCache
export PriorityQueue
export SortedMap
export SortedSet

# The trees below have up to 32 children per node, so five bits of an index choose a child at each level.
# A node never changes while two versions can reach it: an update builds the nodes on one path and refers to all the
# others. So no code here may change a list that a node holds, except the `_in_place` updates and what they call.
#
# The compiler calls `x.append_in_place(v)` for `x := x.append(v)`, and the same for the other updates, when `x` is the
# only reference to its collection. The old version would end there, so it becomes the new one. Its nodes and lists can
# still belong to other versions: `object_held_once`, `item_held_once` and `list_held_once` tell, and what is shared is
# copied first. Code of the program can run in the two hashes, in `values_equal` and when a value is released, and it
# can read `x`. So the key is found before the first change, and an old value lives until the last one.
#
# `list.set` is avoided even on a new list: it compares the old value with the new one, which can read two whole lists
# when the elements are lists.

# A branch has `children` and a leaf has `items`; the other list is empty.
class Node[T]:
    pub children: list[Node[T]]
    pub items: list[T]

    fn new(children: list[Node[T]], items: list[T]):
        self.children = children
        self.items = items

    # The child at `position`, for a change: a copy takes its place when another version holds it too.
    pub fn own_child(self, position: int64) -> Node[T]:
        if not list_held_once(self.children):
            self.children := [...self.children]
        if not item_held_once(self.children, position):
            let shared = self.children.get(position)
            replace_in_place(self.children, position, Node[T](shared.children, shared.items))
        return self.children.get(position)

# A copy of `values` with `value` at `position`, which can be the end.
fn replaced[E](values: list[E], position: int64, value: E) -> list[E]:
    let copy: list[E] = [...values]
    if position < copy.len():
        copy.remove(position)
    copy.insert(position, value)
    return copy

fn inserted[E](values: list[E], position: int64, value: E) -> list[E]:
    let copy: list[E] = [...values]
    copy.insert(position, value)
    return copy

fn without[E](values: list[E], position: int64) -> list[E]:
    let copy: list[E] = [...values]
    copy.remove(position)
    return copy

fn without_last[E](values: list[E]) -> list[E]:
    let copy: list[E] = [...values]
    copy.pop()
    return copy

fn replace_in_place[E](values: list[E], position: int64, value: E) -> None:
    let old = values.remove(position)
    values.insert(position, value)

# The last 1 to 32 elements are in `tail`, outside the tree, so most calls of `append` copy one short list.
# `depth` counts the levels of branches: a tree of depth 1 is a branch whose children are leaves.
export class PersistentVector[T]:
    size: int64 = 0
    depth: int64 = 1
    root: Node[T] = Node[T]([], [])
    tail: list[T] = []

    fn new(items: list[T]):
        self.size := items.len()
        let level: list[Node[T]] = []
        let chunk: list[T] = []
        for item in items:
            if chunk.len() == 32:
                level.append(Node[T]([], chunk))
                chunk := []
            chunk.append(item)
        self.tail := chunk
        loop level.len() > 32:
            let above: list[Node[T]] = []
            let children: list[Node[T]] = []
            for node in level:
                if children.len() == 32:
                    above.append(Node[T](children, []))
                    children := []
                children.append(node)
            above.append(Node[T](children, []))
            level := above
            self.depth := self.depth + 1
        self.root := Node[T](level, [])

    pub static fn default() -> PersistentVector[T]:
        return PersistentVector[T]([])

    fn version(self, size: int64, depth: int64, root: Node[T], tail: list[T]) -> PersistentVector[T]:
        let next = PersistentVector[T]([])
        next.size := size
        next.depth := depth
        next.root := root
        next.tail := tail
        return next

    # The list that holds the element at `index`, which is valid.
    fn chunk(self, index: int64) -> list[T]:
        if index >= self.size - self.tail.len():
            return self.tail
        let node = self.root
        let level = self.depth
        loop level > 0:
            node := node.children.get(index >> (5 * level) & 31)
            level := level - 1
        return node.items

    fn with_item(self, node: Node[T], level: int64, index: int64, value: T) -> Node[T]:
        if level == 0:
            return Node[T]([], replaced(node.items, index & 31, value))
        let position = index >> (5 * level) & 31
        let child = self.with_item(node.children.get(position), level - 1, index, value)
        return Node[T](replaced(node.children, position, child), [])

    # `index` is the index of the first element of `leaf`.
    fn with_leaf(self, node: Node[T], level: int64, index: int64, leaf: Node[T]) -> Node[T]:
        if level == 0:
            return leaf
        let position = index >> (5 * level) & 31
        let below = position < node.children.len() ? node.children.get(position) : Node[T]([], [])
        let child = self.with_leaf(below, level - 1, index, leaf)
        return Node[T](replaced(node.children, position, child), [])

    fn without_leaf(self, node: Node[T], level: int64) -> Node[T]:
        if level > 1:
            let last = node.children.len() - 1
            let child = self.without_leaf(node.children.get(last), level - 1)
            if child.children.len() > 0:
                return Node[T](replaced(node.children, last, child), [])
        return Node[T](without_last(node.children), [])

    pub fn len(self) -> int64:
        return self.size

    pub fn get(self, index: int64) -> T:
        if not (0 <= index < self.size):
            index_error('PersistentVector.get', index, self.size)
        return self.chunk(index).get(index & 31)

    # The compiler calls it for `get(index, fallback)`.
    fn get_or(self, index: int64, fallback: T) -> T:
        return 0 <= index < self.size ? self.chunk(index).get(index & 31) : fallback

    pub fn last(self) -> Option[T]:
        if self.size == 0:
            return None
        return self.tail.get(self.tail.len() - 1)

    pub fn set(self, index: int64, value: T) -> PersistentVector[T]:
        if not (0 <= index < self.size):
            index_error('PersistentVector.set', index, self.size)
        if index >= self.size - self.tail.len():
            return self.version(self.size, self.depth, self.root, replaced(self.tail, index & 31, value))
        return self.version(self.size, self.depth, self.with_item(self.root, self.depth, index, value), self.tail)

    pub fn append(self, value: T) -> PersistentVector[T]:
        if self.tail.len() < 32:
            return self.version(self.size + 1, self.depth, self.root, [...self.tail, value])
        let root = self.root
        let depth = self.depth
        let stored = self.size - 32
        if stored == 32 << (5 * depth):
            root := Node[T]([root], [])
            depth := depth + 1
        root := self.with_leaf(root, depth, stored, Node[T]([], self.tail))
        return self.version(self.size + 1, depth, root, [value])

    fn set_in_place(self, index: int64, value: T) -> PersistentVector[T]:
        if not (0 <= index < self.size):
            index_error('PersistentVector.set', index, self.size)
        if index >= self.size - self.tail.len():
            if not list_held_once(self.tail):
                self.tail := [...self.tail]
            replace_in_place(self.tail, index & 31, value)
            return self
        if not object_held_once(self.root):
            self.root := Node[T](self.root.children, self.root.items)
        let node = self.root
        let level = self.depth
        loop level > 0:
            node := node.own_child(index >> (5 * level) & 31)
            level := level - 1
        if not list_held_once(node.items):
            node.items := [...node.items]
        replace_in_place(node.items, index & 31, value)
        return self

    # A full tail moves to the tree once in 32 calls, so that call makes a new version.
    fn append_in_place(self, value: T) -> PersistentVector[T]:
        if self.tail.len() == 32:
            return self.append(value)
        if not list_held_once(self.tail):
            self.tail := [...self.tail]
        self.tail.append(value)
        self.size := self.size + 1
        return self

    fn pop_in_place(self) -> PersistentVector[T]:
        if self.tail.len() <= 1:
            return self.pop()
        if not list_held_once(self.tail):
            self.tail := [...self.tail]
        let last = self.tail.pop()
        self.size := self.size - 1
        return self

    pub fn pop(self) -> PersistentVector[T]:
        if self.size <= 1:
            return PersistentVector[T]([])
        if self.tail.len() > 1:
            return self.version(self.size - 1, self.depth, self.root, without_last(self.tail))
        let tail = self.chunk(self.size - 2)
        let root = self.without_leaf(self.root, self.depth)
        if self.depth > 1 and root.children.len() == 1:
            return self.version(self.size - 1, self.depth - 1, root.children.get(0), tail)
        return self.version(self.size - 1, self.depth, root, tail)

    pub fn equals(self, other: PersistentVector[T]) -> bool:
        if self.size != other.size:
            return false
        for start in range(0, self.size, 32):
            if self.chunk(start) != other.chunk(start):
                return false
        return true

    # The compiler calls it, and only when the elements can be hashed. Equal vectors have equal chunks.
    fn hash(self) -> int64:
        let hash = self.size
        for start in range(0, self.size, 32):
            hash := hash_of((hash, hash_of(self.chunk(start))))
        return hash

    # The compiler calls it, and only when the elements can change.
    fn clone(self) -> PersistentVector[T]:
        return PersistentVector[T](clone_of(self.to_list()))

    # The text of the items, as for a list.
    pub fn to_string(self) -> string:
        return `{self.to_list()}`

    pub fn to_list(self) -> list[T]:
        let items: list[T] = []
        for start in range(0, self.size, 32):
            for item in self.chunk(start):
                items.append(item)
        return items

    pub fn contains(self, value: T) -> bool:
        for start in range(0, self.size, 32):
            if value in self.chunk(start):
                return true
        return false

    pub fn iter(self) -> Iterator[T]:
        for start in range(0, self.size, 32):
            yield from self.chunk(start)

    pub fn reversed(self) -> Iterator[T]:
        for start in reversed(range(0, self.size, 32)):
            yield from reversed(self.chunk(start))

# A node of a map holds the entries and the children of up to 32 slots; five bits of the hash choose the slot.
# Bit n of `entry_bits` or `child_bits` says that slot n has an entry or a child, and the lists follow the order of
# the bits. That hash is the same in every run, which keeps the order of the entries, but anybody can choose keys that
# share all 64 bits of it. So the levels below it use the bits of a second hash, with the secret of the process. Only
# objects whose `hash` gives one number share a node at the last level, which has no bits.
const SECRET_LEVEL: int64 = 13
const LAST_LEVEL: int64 = 26

class MapNode[K, V]:
    pub level: int64
    pub entry_bits: int64 = 0
    pub child_bits: int64 = 0
    pub keys: list[K] = []
    pub values: list[V] = []
    pub children: list[MapNode[K, V]] = []

    fn new(level: int64):
        self.level = level

    # `hash` is the one that this level uses.
    fn bit(self, hash: int64) -> int64:
        let level = self.level < SECRET_LEVEL ? self.level : self.level - SECRET_LEVEL
        return int64(1) << (hash >> (5 * level) & 31)

    # The hash of `key` that the children of this node use.
    fn child_hash(self, key: K) -> int64:
        return self.level + 1 < SECRET_LEVEL ? hash_of(key) : secret_hash_of(key)

    # The same, when `hash` is the one that this node uses.
    fn next_hash(self, key: K, hash: int64) -> int64:
        return self.level + 1 == SECRET_LEVEL ? secret_hash_of(key) : hash

    # Where `key` is in `keys`, or -1.
    pub fn find(self, key: K, hash: int64) -> int64:
        if self.level == LAST_LEVEL:
            for index in range(self.keys.len()):
                if values_equal(self.keys.get(index), key):
                    return index
            return -1
        let bit = self.bit(hash)
        if self.entry_bits & bit == 0:
            return -1
        let index = popcount(self.entry_bits & (bit - 1))
        return values_equal(self.keys.get(index), key) ? index : -1

    # The deepest node on the path of `key`, the only one that can hold it. This node is the root.
    pub fn holder(self, key: K, hash: int64) -> MapNode[K, V]:
        let node = self
        let rest = hash
        loop node.child_bits != 0:
            let bit = int64(1) << (rest & 31)
            if node.child_bits & bit == 0:
                break
            node := node.children.get(popcount(node.child_bits & (bit - 1)))
            rest := node.level == SECRET_LEVEL ? secret_hash_of(key) : rest >> 5
        return node

    # The index of `key` in this node, its holder, or -1.
    pub fn index_of(self, key: K, hash: int64) -> int64:
        return self.find(key, self.level < SECRET_LEVEL ? hash : secret_hash_of(key))

    # The level of the holder of `key`, the hash that it uses, and the index there. An update in place needs all three
    # before its first change, and no reference to the holder, which would make a copy of it.
    pub fn place(self, key: K, hash: int64) -> tuple[int64, int64, int64]:
        let holder = self.holder(key, hash)
        let last = holder.level < SECRET_LEVEL ? hash : secret_hash_of(key)
        return (holder.level, last, holder.find(key, last))

    fn with_entries(self, bits: int64, keys: list[K], values: list[V]) -> MapNode[K, V]:
        let node = MapNode[K, V](self.level)
        node.entry_bits := bits
        node.keys := keys
        node.values := values
        node.child_bits := self.child_bits
        node.children := self.children
        return node

    fn with_children(self, bits: int64, children: list[MapNode[K, V]]) -> MapNode[K, V]:
        let node = self.with_entries(self.entry_bits, self.keys, self.values)
        node.child_bits := bits
        node.children := children
        return node

    pub fn put(self, key: K, value: V, hash: int64) -> MapNode[K, V]:
        let found = self.find(key, hash)
        if found >= 0:
            return self.with_entries(self.entry_bits, self.keys, replaced(self.values, found, value))
        if self.level == LAST_LEVEL:
            return self.with_entries(0, [...self.keys, key], [...self.values, value])
        let bit = self.bit(hash)
        let slot = popcount(self.child_bits & (bit - 1))
        if self.child_bits & bit != 0:
            let child = self.children.get(slot).put(key, value, self.next_hash(key, hash))
            return self.with_children(self.child_bits, replaced(self.children, slot, child))
        let index = popcount(self.entry_bits & (bit - 1))
        if self.entry_bits & bit == 0:
            return self.with_entries(
                self.entry_bits | bit, inserted(self.keys, index, key), inserted(self.values, index, value)
            )
        # Another key has the slot, so both move to a new child.
        let other = self.keys.get(index)
        let child = MapNode[K, V](self.level + 1).put(other, self.values.get(index), self.child_hash(other))
        let both = child.put(key, value, self.next_hash(key, hash))
        let node = self.with_children(self.child_bits | bit, inserted(self.children, slot, both))
        return node.with_entries(self.entry_bits ^ bit, without(self.keys, index), without(self.values, index))

    # The node without `key`, which it holds. A child that keeps one entry gives it back to its parent.
    pub fn without_key(self, key: K, hash: int64) -> MapNode[K, V]:
        let found = self.find(key, hash)
        let bit = self.level == LAST_LEVEL ? int64(0) : self.bit(hash)
        if found >= 0:
            return self.with_entries(self.entry_bits & ~bit, without(self.keys, found), without(self.values, found))
        let slot = popcount(self.child_bits & (bit - 1))
        let child = self.children.get(slot).without_key(key, self.next_hash(key, hash))
        if child.keys.len() != 1 or child.children.len() > 0:
            return self.with_children(self.child_bits, replaced(self.children, slot, child))
        let index = popcount(self.entry_bits & (bit - 1))
        let keys = inserted(self.keys, index, child.keys.get(0))
        let values = inserted(self.values, index, child.values.get(0))
        let node = self.with_children(self.child_bits ^ bit, without(self.children, slot))
        return node.with_entries(self.entry_bits | bit, keys, values)

    fn own_entries(self) -> None:
        if not list_held_once(self.keys):
            self.keys := [...self.keys]
        if not list_held_once(self.values):
            self.values := [...self.values]

    # Whether the path of `hash` goes on to a child.
    pub fn leads_on(self, hash: int64) -> bool:
        return self.child_bits != 0 and self.child_bits & self.bit(hash) != 0

    # The child on the path of `hash`, for a change: a copy takes its place when another version holds it too.
    pub fn own_child(self, hash: int64) -> MapNode[K, V]:
        let position = popcount(self.child_bits & (self.bit(hash) - 1))
        if not list_held_once(self.children):
            self.children := [...self.children]
        if not item_held_once(self.children, position):
            let shared = self.children.get(position)
            replace_in_place(self.children, position, shared.copy())
        return self.children.get(position)

    pub fn copy(self) -> MapNode[K, V]:
        return self.with_entries(self.entry_bits, self.keys, self.values)

    # Set the entry at `found`, or add one when `found` is -1. This node is the holder of `hash`.
    pub fn put_entry(self, key: K, value: V, hash: int64, found: int64) -> None:
        self.own_entries()
        if found >= 0:
            replace_in_place(self.values, found, value)
            return
        if self.level == LAST_LEVEL:
            self.keys.append(key)
            self.values.append(value)
            return
        let bit = self.bit(hash)
        let index = popcount(self.entry_bits & (bit - 1))
        if self.entry_bits & bit == 0:
            self.keys.insert(index, key)
            self.values.insert(index, value)
            self.entry_bits := self.entry_bits | bit
            return
        # Another key has the slot, so both move to a new child.
        let other = self.keys.get(index)
        let child = MapNode[K, V](self.level + 1).put(other, self.values.get(index), self.child_hash(other))
        child := child.put(key, value, self.next_hash(key, hash))
        if not list_held_once(self.children):
            self.children := [...self.children]
        self.children.insert(popcount(self.child_bits & (bit - 1)), child)
        self.child_bits := self.child_bits | bit
        self.keys.remove(index)
        self.values.remove(index)
        self.entry_bits := self.entry_bits ^ bit

    # Remove the entry at `found` of the holder of a key. `hash` is the one that this level uses, and `secret` the one
    # of the levels from SECRET_LEVEL on. A child that keeps one entry gives it back to its parent.
    pub fn drop_entry(self, hash: int64, secret: int64, found: int64) -> None:
        let bit = self.level == LAST_LEVEL ? int64(0) : self.bit(hash)
        if not self.leads_on(hash):
            self.own_entries()
            self.keys.remove(found)
            self.values.remove(found)
            self.entry_bits := self.entry_bits & ~bit
            return
        let child = self.own_child(hash)
        child.drop_entry(child.level < SECRET_LEVEL ? hash : secret, secret, found)
        if child.keys.len() == 1 and child.children.len() == 0:
            self.own_entries()
            let index = popcount(self.entry_bits & (bit - 1))
            self.keys.insert(index, child.keys.get(0))
            self.values.insert(index, child.values.get(0))
            self.entry_bits := self.entry_bits | bit
            self.children.remove(popcount(self.child_bits & (bit - 1)))
            self.child_bits := self.child_bits ^ bit

# The node at `level` for the entries at the indexes in `order`. It makes each child before the node that holds it.
fn map_node[K, V](
    level: int64, keys: list[K], values: list[V], hashes: list[int64], order: list[int64]
) -> MapNode[K, V]:
    let node = MapNode[K, V](level)
    if level == LAST_LEVEL:
        for index in order:
            node.keys.append(keys.get(index))
            node.values.append(values.get(index))
        return node
    if level == SECRET_LEVEL:
        for index in order:
            hashes.set(index, secret_hash_of(keys.get(index)))
    let shift = 5 * (level < SECRET_LEVEL ? level : level - SECRET_LEVEL)
    # The slots that one entry has, and those that several entries share.
    let used: int64 = 0
    let shared: int64 = 0
    for index in order:
        let bit = int64(1) << (hashes.get(index) >> shift & 31)
        shared := shared | used & bit
        used := used | bit
    # The entries of each used slot, in the order of the slots.
    let groups: list[list[int64]] = []
    for _ in range(popcount(used)):
        groups.append([])
    for index in order:
        let bit = int64(1) << (hashes.get(index) >> shift & 31)
        groups.get(popcount(used & (bit - 1))).append(index)
    for group in groups:
        if group.len() > 1:
            node.children.append(map_node(level + 1, keys, values, hashes, group))
        else:
            node.keys.append(keys.get(group.get(0)))
            node.values.append(values.get(group.get(0)))
    node.child_bits := shared
    node.entry_bits := used ^ shared
    return node

export class PersistentMap[K, V]:
    size: int64 = 0
    root: MapNode[K, V] = MapNode[K, V](0)

    fn new(items: map[K, V]):
        let keys = items.keys()
        let hashes: list[int64] = []
        for key in keys:
            hashes.append(hash_of(key))
        if keys.len() > 0:
            self.root := map_node(0, keys, items.values(), hashes, [...range(keys.len())])
        self.size := keys.len()

    pub static fn default() -> PersistentMap[K, V]:
        return PersistentMap[K, V]({})

    fn version(self, size: int64, root: MapNode[K, V]) -> PersistentMap[K, V]:
        let next = PersistentMap[K, V]({})
        next.size := size
        next.root := root
        return next

    fn nodes(self) -> list[MapNode[K, V]]:
        let found = [self.root]
        let next: int64 = 0
        loop next < found.len():
            for child in found.get(next).children:
                found.append(child)
            next := next + 1
        return found

    pub fn len(self) -> int64:
        return self.size

    pub fn contains(self, key: K) -> bool:
        let hash = hash_of(key)
        return self.root.holder(key, hash).index_of(key, hash) >= 0

    pub fn get(self, key: K) -> Option[V]:
        let hash = hash_of(key)
        let node = self.root.holder(key, hash)
        let index = node.index_of(key, hash)
        return index < 0 ? None : node.values.get(index)

    # The compiler calls it for `get(key, fallback)`.
    fn get_or(self, key: K, fallback: V) -> V:
        let hash = hash_of(key)
        let node = self.root.holder(key, hash)
        let index = node.index_of(key, hash)
        return index < 0 ? fallback : node.values.get(index)

    pub fn set(self, key: K, value: V) -> PersistentMap[K, V]:
        let size = self.contains(key) ? self.size : self.size + 1
        return self.version(size, self.root.put(key, value, hash_of(key)))

    pub fn remove(self, key: K) -> PersistentMap[K, V]:
        if not self.contains(key):
            return self
        return self.version(self.size - 1, self.root.without_key(key, hash_of(key)))

    fn set_in_place(self, key: K, value: V) -> PersistentMap[K, V]:
        let hash = hash_of(key)
        let (last, secret, found) = self.root.place(key, hash)
        if not object_held_once(self.root):
            self.root := self.root.copy()
        let node = self.root
        loop node.level < last:
            node := node.own_child(node.level < SECRET_LEVEL ? hash : secret)
        node.put_entry(key, value, secret, found)
        if found < 0:
            self.size := self.size + 1
        return self

    fn remove_in_place(self, key: K) -> PersistentMap[K, V]:
        let hash = hash_of(key)
        let (_, secret, found) = self.root.place(key, hash)
        if found < 0:
            return self
        let old_key = self.root.holder(key, hash).keys.get(found)
        let old_value = self.root.holder(key, hash).values.get(found)
        if not object_held_once(self.root):
            self.root := self.root.copy()
        self.root.drop_entry(hash, secret, found)
        self.size := self.size - 1
        return self

    pub fn equals(self, other: PersistentMap[K, V]) -> bool:
        if self.size != other.size:
            return false
        for node in self.nodes():
            for index in range(node.keys.len()):
                let key = node.keys.get(index)
                let value = node.values.get(index)
                if not other.contains(key) or not values_equal(other.get(key, value), value):
                    return false
        return true

    # The order of two keys with the same hash depends on the updates, and `^` gives one result for every order.
    fn hash(self) -> int64:
        let hash = self.size
        for node in self.nodes():
            for index in range(node.keys.len()):
                hash := hash ^ hash_of((hash_of(node.keys.get(index)), hash_of(node.values.get(index))))
        return hash

    fn clone(self) -> PersistentMap[K, V]:
        return PersistentMap[K, V](clone_of(self.to_map()))

    # The text of the entries, as for a map.
    pub fn to_string(self) -> string:
        return `{self.to_map()}`

    pub fn to_map(self) -> map[K, V]:
        let items: map[K, V] = {}
        for node in self.nodes():
            for index in range(node.keys.len()):
                items.set(node.keys.get(index), node.values.get(index))
        return items

    pub fn iter(self) -> Iterator[Entry[K, V]]:
        let nodes = [self.root]
        loop nodes.len() > 0:
            let node = nodes.remove(nodes.len() - 1)
            let items: map[K, V] = {}
            for index in range(node.keys.len()):
                items.set(node.keys.get(index), node.values.get(index))
            yield from items
            for child in node.children:
                nodes.append(child)

export class PersistentSet[T]:
    entries: PersistentMap[T, bool] = PersistentMap[T, bool]({})

    fn new(items: set[T]):
        let entries: map[T, bool] = {}
        for item in items:
            entries.set(item, true)
        self.entries := PersistentMap[T, bool](entries)

    pub static fn default() -> PersistentSet[T]:
        return PersistentSet[T]({})

    fn version(self, entries: PersistentMap[T, bool]) -> PersistentSet[T]:
        let next = PersistentSet[T]({})
        next.entries := entries
        return next

    pub fn len(self) -> int64:
        return self.entries.len()

    pub fn contains(self, value: T) -> bool:
        return self.entries.contains(value)

    pub fn add(self, value: T) -> PersistentSet[T]:
        return self.contains(value) ? self : self.version(self.entries.set(value, true))

    pub fn remove(self, value: T) -> PersistentSet[T]:
        return self.contains(value) ? self.version(self.entries.remove(value)) : self

    fn add_in_place(self, value: T) -> PersistentSet[T]:
        if not self.contains(value):
            self.entries := self.entries.set(value, true)
        return self

    fn remove_in_place(self, value: T) -> PersistentSet[T]:
        self.entries := self.entries.remove(value)
        return self

    pub fn equals(self, other: PersistentSet[T]) -> bool:
        return self.entries.equals(other.entries)

    fn hash(self) -> int64:
        return hash_of(self.entries)

    fn clone(self) -> PersistentSet[T]:
        return PersistentSet[T](clone_of(self.to_set()))

    # The text of the values, as for a set.
    pub fn to_string(self) -> string:
        return `{self.to_set()}`

    pub fn to_set(self) -> set[T]:
        let items: set[T] = {}
        for key in self.entries.to_map():
            items.add(key)
        return items

    pub fn iter(self) -> Iterator[T]:
        for entry in self.entries.iter():
            yield entry.key

# Several values for one key. The keys keep the order in which they came, and the values of a key too. A key without
# values is not in `entries`. Every change calls a method of `entries`, so a loop over the map notices it.
@derive(Cloneable)
export class MultiMap[K, V]:
    size: int64 = 0
    entries: map[K, list[V]] = {}

    fn new(items: map[K, list[V]] = {}):
        for key, values in items:
            for value in values:
                self.add(key, value)

    pub static fn default() -> MultiMap[K, V]:
        return MultiMap[K, V]()

    pub fn len(self) -> int64:
        return self.size

    pub fn contains(self, key: K) -> bool:
        return key in self.entries

    pub fn add(self, key: K, value: V) -> None:
        match self.entries.get(key):
            None => self.entries.set(key, [value])
            values: list[V] => values.append(value)
        self.size := self.size + 1

    pub fn get(self, key: K) -> Option[V]:
        let values = self.entries.get(key)
        if values is None or values.len() == 0:
            return None
        return values.get(0)

    # The compiler calls it for `get(key, fallback)`.
    fn get_or(self, key: K, fallback: V) -> V:
        let values = self.entries.get(key)
        if values is None or values.len() == 0:
            return fallback
        return values.get(0)

    pub fn get_all(self, key: K) -> list[V]:
        return match self.entries.get(key):
            None => []
            values: list[V] => [...values]

    pub fn set(self, key: K, value: V) -> None:
        let values = self.entries.get(key)
        self.size := self.size - (values is None ? 0 : values.len()) + 1
        self.entries.set(key, [value])

    pub fn remove(self, key: K) -> list[V]:
        let values: list[V] = self.entries.remove(key) ?? []
        self.size := self.size - values.len()
        return values

    pub fn clear(self) -> None:
        self.entries.clear()
        self.size := 0

    pub fn equals(self, other: MultiMap[K, V]) -> bool:
        return self.entries == other.entries

    pub fn to_list(self) -> list[Entry[K, V]]:
        let items: list[Entry[K, V]] = []
        for key, values in self.entries:
            for value in values:
                items.append((key, value))
        return items

    # The text of the keys with their values, as for a map of lists.
    pub fn to_string(self) -> string:
        return `{self.entries}`

    pub fn iter(self) -> Iterator[Entry[K, V]]:
        for key, values in self.entries:
            for value in values:
                yield (key, value)

    # The compiler calls it for a loop with one name, which gives a key with several values once.
    fn iter_keys(self) -> Iterator[K]:
        let size = self.size
        for key in self.entries:
            yield key
            try unchanged(self.size == size)  # `add` to a key that is there changes only its list
