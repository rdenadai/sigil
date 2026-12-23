module std.collections

# The trees below have up to 32 children per node, so five bits of an index choose a child at each level.
# A node never changes after it is built: an update builds the nodes on one path and refers to all the others.
# So no code here may change a list that a node holds, and `list.set` is avoided even on a new list:
# it compares the old value with the new one, which reads two whole subtrees when the values are nodes.

# A branch has `children` and a leaf has `items`; the other list is empty.
class Node[T]:
    pub children: list[Node[T]]
    pub items: list[T]

    fn new(children: list[Node[T]], items: list[T]):
        self.children = children
        self.items = items

# A copy of `values` with `value` at `position`, which can be the end.
fn replaced[E](values: list[E], position: int64, value: E) -> list[E]:
    let copy: list[E] = [...values]
    if position < copy.len():
        copy.remove(position)
    copy.insert(position, value)
    return copy

fn without_last[E](values: list[E]) -> list[E]:
    let copy: list[E] = [...values]
    copy.pop()
    return copy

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

    fn version(self, size: int64, depth: int64, root: Node[T], tail: list[T]) -> PersistentVector[T]:
        let next = PersistentVector[T]([])
        next.size := size
        next.depth := depth
        next.root := root
        next.tail := tail
        return next

    fn check(self, operation: string, index: int64) -> None:
        if index < 0 or index >= self.size:
            index_error(operation, index, self.size)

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
        self.check('PersistentVector.get', index)
        return self.chunk(index).get(index & 31)

    pub fn last(self) -> Option[T]:
        if self.size == 0:
            return None
        return self.tail.get(self.tail.len() - 1)

    pub fn set(self, index: int64, value: T) -> PersistentVector[T]:
        self.check('PersistentVector.set', index)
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

    pub fn to_list(self) -> list[T]:
        let items: list[T] = []
        for start in range(0, self.size, 32):
            for item in self.chunk(start):
                items.append(item)
        return items

    pub fn iter(self) -> Iterator[T]:
        for start in range(0, self.size, 32):
            yield from self.chunk(start)
