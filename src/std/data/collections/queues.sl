module std.data.collections.queues

# Ends a loop over a collection that changed since the loop began, as a list does.
export fn unchanged(same: bool) -> Result[None, PipelineError]:
    return same ? Ok(None) : Err(PipelineError { code: 'source_mutated', message: 'source mutated during iteration' })

# Two lists: `back` holds the end, and `front` the beginning in reverse, so both ends of the queue are ends of a list.
# When one is empty, it takes half of the other: every item moves at most a few times, whatever the program does.
@derive(Cloneable)
export class Deque[T]:
    front: list[T] = []
    back: list[T] = []
    limit: int64
    changes: int64 = 0

    fn new(items: list[T] = [], limit: int64 = 0):
        requires limit >= 0
        self.limit = limit
        for item in items:
            self.append(item)

    pub static fn default() -> Deque[T]:
        return Deque[T]()

    pub fn len(self) -> int64:
        return self.front.len() + self.back.len()

    pub fn contains(self, value: T) -> bool:
        return value in self.front or value in self.back

    pub fn append(self, value: T) -> None:
        self.changes := self.changes + 1
        self.back.append(value)
        if self.limit > 0 and self.len() > self.limit:
            self.pop_first()

    pub fn append_first(self, value: T) -> None:
        self.changes := self.changes + 1
        self.front.append(value)
        if self.limit > 0 and self.len() > self.limit:
            self.pop()

    pub fn pop(self) -> Option[T]:
        self.changes := self.changes + 1
        if self.back.len() == 0:
            self.back := taken_half(self.front)
        return self.back.pop()

    pub fn pop_first(self) -> Option[T]:
        self.changes := self.changes + 1
        if self.front.len() == 0:
            self.front := taken_half(self.back)
        return self.front.pop()

    pub fn first(self) -> Option[T]:
        return self.len() == 0 ? None : self.at(0)

    pub fn last(self) -> Option[T]:
        return self.len() == 0 ? None : self.at(self.len() - 1)

    pub fn get(self, index: int64) -> T:
        if not (0 <= index < self.len()):
            index_error('Deque.get', index, self.len())
        return self.at(index)

    # The compiler calls it for `get(index, fallback)`.
    fn get_or(self, index: int64, fallback: T) -> T:
        return 0 <= index < self.len() ? self.at(index) : fallback

    pub fn set(self, index: int64, value: T) -> None:
        if not (0 <= index < self.len()):
            index_error('Deque.set', index, self.len())
        self.changes := self.changes + 1
        let before = self.front.len()
        if index < before:
            self.front.set(before - 1 - index, value)
        else:
            self.back.set(index - before, value)

    pub fn clear(self) -> None:
        self.changes := self.changes + 1
        self.front := []
        self.back := []

    pub fn equals(self, other: Deque[T]) -> bool:
        return self.to_list() == other.to_list()

    pub fn to_list(self) -> list[T]:
        let items = [...self.front]
        items.reverse()
        return [...items, ...self.back]

    pub fn iter(self) -> Iterator[T]:
        let changes = self.changes
        for index in range(self.len()):
            yield self.at(index)
            try unchanged(self.changes == changes)

    # reversed(queue): from the last item to the first.
    pub fn reversed(self) -> Iterator[T]:
        let changes = self.changes
        for index in range(self.len() - 1, -1, -1):
            yield self.at(index)
            try unchanged(self.changes == changes)

    # The text of the items, as for a list.
    pub fn to_string(self) -> string:
        return `{self.to_list()}`

    fn at(self, index: int64) -> T:
        let before = self.front.len()
        return index < before ? self.front.get(before - 1 - index) : self.back.get(index - before)

# Take the first half of a list out of it, the first item last.
fn taken_half[T](items: list[T]) -> list[T]:
    let count = (items.len() + 1) // 2
    let half: list[T] = []
    let rest: list[T] = []
    for index, item in items:
        if index < count:
            half.append(item)
        else:
            rest.append(item)
    half.reverse()
    items.clear()
    for item in rest:
        items.append(item)
    return half

# An abstract class, because only `Ranked` knows the type of what `by` gives. The compiler writes
# `PriorityQueue[T](...)` as a call of `ranked`, with `lambda item => item` when `by` is left out.
export abstract class PriorityQueue[T]:
    static fn ranked[K: Comparable](
        items: list[T] = [], by: Callable[T, K], descending: bool = false
    ) -> PriorityQueue[T]:
        return Ranked[T, K](by, descending, items)

    pub fn add(self, item: T) -> None:
        pass

    pub fn pop(self) -> Option[T]:
        pass

    pub fn first(self) -> Option[T]:
        pass

    pub fn len(self) -> int64:
        pass

    pub fn contains(self, item: T) -> bool:
        pass

    pub fn clear(self) -> None:
        pass

    pub fn equals(self, other: PriorityQueue[T]) -> bool:
        pass

    # The items in the order in which `pop` gives them
    fn ordered(self) -> list[T]:
        pass

    pub fn to_list(self) -> list[T]:
        pass

    # The text of the items in the order in which `pop` gives them, as for a list.
    pub fn to_string(self) -> string:
        return `{self.ordered()}`

    pub fn iter(self) -> Iterator[T]:
        pass

# A heap: an item never comes after the two at `2 * index + 1` and `2 * index + 2`. The three lists have one entry for
# each item: the item, the value of `by`, and the number of items that came before it, which decides between equal ones.
class Ranked[T, K: Comparable](PriorityQueue[T]):
    by: Callable[T, K]
    descending: bool
    items: list[T] = []
    ranks: list[K] = []
    turns: list[int64] = []
    turn: int64 = 0
    changes: int64 = 0

    fn new(by: Callable[T, K], descending: bool, items: list[T] = []):
        self.by = by
        self.descending = descending
        if can_heapify(self.ranks):
            # Evaluate by once in input order, even when equal ranks come out in descending order.
            for item in items:
                let rank = by(item)
                self.turn += 1
                self.items.append(item)
                self.ranks.append(rank)
                self.turns.append(self.turn)
            # Children are heaps before their parent is sifted down.
            let count = self.items.len()
            let index = count // 2
            loop index > 0:
                index -= 1
                self.sift_down(index, count, self.items.get(index), self.ranks.get(index), self.turns.get(index))
        else:
            # A custom compare can have effects or fail between calls to by.
            for item in items:
                self.add(item)

    pub override fn add(self, item: T) -> None:
        let by = self.by
        let rank = by(item)
        self.changes := self.changes + 1
        self.turn := self.turn + 1
        let index = self.items.len()
        self.items.append(item)
        self.ranks.append(rank)
        self.turns.append(self.turn)
        # Move the ones above it down until its place is found.
        loop index > 0 and self.precedes(rank, self.turn, (index - 1) // 2):
            self.move((index - 1) // 2, index)
            index := (index - 1) // 2
        self.put(index, item, rank, self.turn)

    pub override fn pop(self) -> Option[T]:
        let count = self.items.len() - 1
        if count < 0:
            return None
        self.changes := self.changes + 1
        let item = self.items.remove(count)
        let rank = self.ranks.remove(count)
        let turn = self.turns.remove(count)
        if count == 0:
            return item
        let smallest = self.items.get(0)
        # The last one goes to the top, and the ones that precede it move up.
        self.sift_down(0, count, item, rank, turn)
        return smallest

    fn sift_down(self, index: int64, count: int64, item: T, rank: K, turn: int64) -> None:
        loop 2 * index + 1 < count:
            let below = 2 * index + 1
            if below + 1 < count and self.precedes(self.ranks.get(below + 1), self.turns.get(below + 1), below):
                below += 1
            if self.precedes(rank, turn, below):
                break
            self.move(below, index)
            index := below
        self.put(index, item, rank, turn)

    # Whether an item comes out before the one at `index`
    fn precedes(self, rank: K, turn: int64, index: int64) -> bool:
        let other = self.ranks.get(index)
        if rank < other:
            return not self.descending
        if other < rank:
            return self.descending
        # They are equal, or one of them is NaN, which `compare` puts last.
        let order = rank.compare(other)
        return order == 0 ? turn < self.turns.get(index) : (order < 0) != self.descending

    fn move(self, source: int64, target: int64) -> None:
        self.put(target, self.items.get(source), self.ranks.get(source), self.turns.get(source))

    fn put(self, index: int64, item: T, rank: K, turn: int64) -> None:
        self.items.set(index, item)
        self.ranks.set(index, rank)
        self.turns.set(index, turn)

    pub override fn first(self) -> Option[T]:
        return self.items.len() == 0 ? None : self.items.get(0)

    pub override fn len(self) -> int64:
        return self.items.len()

    pub override fn contains(self, item: T) -> bool:
        return item in self.items

    pub override fn clear(self) -> None:
        self.changes := self.changes + 1
        self.items := []
        self.ranks := []
        self.turns := []

    # Two queues are equal when they give equal items in the same order.
    pub override fn equals(self, other: PriorityQueue[T]) -> bool:
        return self.len() == other.len() and self.ordered() == other.ordered()

    override fn ordered(self) -> list[T]:
        let rest = Ranked[T, K](self.by, self.descending)
        rest.items := [...self.items]
        rest.ranks := [...self.ranks]
        rest.turns := [...self.turns]
        let items: list[T] = []
        loop rest.len() > 0:
            items.append(rest.items.get(0))
            rest.pop()
        return items

    pub override fn to_list(self) -> list[T]:
        return [...self.items]

    pub override fn iter(self) -> Iterator[T]:
        let changes = self.changes
        for index in range(self.items.len()):
            yield self.items.get(index)
            try unchanged(self.changes == changes)
