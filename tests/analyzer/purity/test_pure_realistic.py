"""Functions that people write and that change nothing of their caller: the check must accept every one of them."""

from __future__ import annotations

import pytest

from tests.analyzer.purity import programs

# docs/examples/04-expert/29-pure-functions.sl
HEADER = """class Item:
    pub name: string = ''
    pub tags: list[string] = []
    pub price: int64 = 0
class Order:
    pub items: list[Item] = []
    pub notes: list[string] = []
class Node:
    pub value: int64 = 0
    pub kids: list[Node] = []
class Stack:
    pub values: list[int64] = []
    pub fn push(self, value: int64) -> None:
        self.values.append(value)
    pub fn pop(self) -> int64:
        return self.values.pop() ?? 0
record Point:
    x: int64
    y: int64
fn item(name: string, price: int64) -> Item:
    let made = Item()
    made.name := name
    made.price := price
    return made
fn copy_of(source: Item) -> Item:
    let made = item(source.name, source.price)
    made.tags := [...source.tags]
    return made
"""

SOURCES = {
    "merge-sort": """pure fn merge(left: list[int64], right: list[int64]) -> list[int64]:
    if left.len() == 0:
        return right
    if right.len() == 0:
        return left
    let out: list[int64] = []
    let i: int64 = 0
    let j: int64 = 0
    loop i < left.len() and j < right.len():
        if left.get(i) <= right.get(j):
            out.append(left.get(i))
            i += 1
        else:
            out.append(right.get(j))
            j += 1
    loop i < left.len():
        out.append(left.get(i))
        i += 1
    loop j < right.len():
        out.append(right.get(j))
        j += 1
    return out
pure fn merge_sort(values: list[int64]) -> list[int64]:
    if values.len() <= 1:
        return values
    let left: list[int64] = []
    let right: list[int64] = []
    for index, value in values:
        if index % 2 == 0:
            left.append(value)
        else:
            right.append(value)
    return merge(merge_sort(left), merge_sort(right))
""",
    "quick-sort": """pure fn quick_sort(values: list[int64]) -> list[int64]:
    if values.len() < 2:
        return values
    let pivot = values.get(0)
    let less: list[int64] = []
    let same: list[int64] = []
    let more: list[int64] = []
    for value in values:
        if value < pivot:
            less.append(value)
        else if value == pivot:
            same.append(value)
        else:
            more.append(value)
    return [...quick_sort(less), ...same, ...quick_sort(more)]
""",
    "insertion-sort": """pure fn sorted(values: list[int64]) -> list[int64]:
    let out = [...values]
    let i: int64 = 1
    loop i < out.len():
        let j = i
        loop j > 0 and out.get(j - 1) > out.get(j):
            let held = out.get(j)
            out.set(j, out.get(j - 1))
            out.set(j - 1, held)
            j -= 1
        i += 1
    return out
""",
    "clean-words": """pure fn clean(words: list[string]) -> list[string]:
    if words.len() == 0:
        return words
    let out: list[string] = []
    for word in words:
        let trimmed = word.trim()
        if trimmed.len() > 0 and not out.contains(trimmed):
            out.append(trimmed)
    out.sort()
    return out
""",
    "take-first": """pure fn first(values: list[int64], count: int64) -> list[int64]:
    if count >= values.len():
        return values
    let out: list[int64] = []
    for value in values:
        if out.len() < count:
            out.append(value)
    return out
""",
    "count-words": """pure fn count(words: list[string]) -> map[string, int64]:
    let found: map[string, int64] = {}
    for word in words:
        found.set(word, found.get(word, 0) + 1)
    return found
""",
    "group-by-name": """pure fn group(items: list[Item]) -> map[string, list[Item]]:
    let groups: map[string, list[Item]] = {}
    for one in items:
        let known = groups.get(one.name, [])
        known.append(one)
        groups.set(one.name, known)
    return groups
""",
    "map-totals": """pure fn total(prices: map[string, int64]) -> Result[int64, PipelineError]:
    let sum: int64 = 0
    for entry in iter(prices):
        sum += entry.value
    return Ok(sum)
""",
    "map-inverted": """pure fn inverted(names: map[string, string]) -> Result[map[string, string], PipelineError]:
    let out: map[string, string] = {}
    for entry in iter(names):
        out.set(entry.value, entry.key)
    return Ok(out)
""",
    "map-of-copies": """pure fn copies(shelf: map[string, Item]) -> Result[map[string, Item], PipelineError]:
    let out: map[string, Item] = {}
    for entry in iter(shelf):
        let copied = copy_of(entry.value)
        copied.tags.append('copied')
        out.set(entry.key, copied)
    return Ok(out)
""",
    "with-tag": """pure fn with_tag(source: Item, tag: string) -> Item:
    if source.tags.contains(tag):
        return source
    let made = copy_of(source)
    made.tags.append(tag)
    return made
""",
    "order-copy": """pure fn discounted(order: Order, percent: int64) -> Order:
    let made = Order()
    made.notes := [...order.notes, 'discount']
    for one in order.items:
        let cheaper = copy_of(one)
        cheaper.price -= cheaper.price * percent // 100
        made.items.append(cheaper)
    return made
""",
    "order-total": """pure fn total(order: Order) -> int64:
    let sum: int64 = 0
    for one in order.items:
        sum += one.price
    return sum
""",
    "cheapest": """pure fn cheapest(items: list[Item], other: Item) -> Item:
    let best = other
    for one in items:
        if one.price < best.price:
            best := one
    return best
""",
    "tree-sum": """pure fn sum(node: Node) -> int64:
    let total = node.value
    for kid in node.kids:
        total += sum(kid)
    return total
""",
    "tree-copy": """pure fn doubled(node: Node) -> Node:
    let made = Node()
    made.value := node.value * 2
    for kid in node.kids:
        made.kids.append(doubled(kid))
    return made
""",
    "tree-values": """fn collect(node: Node, out: list[int64]) -> None:
    out.append(node.value)
    for kid in node.kids:
        collect(kid, out)
pure fn values(root: Node) -> list[int64]:
    let out: list[int64] = []
    collect(root, out)
    return out
""",
    "breadth-first": """pure fn walk(root: Node) -> list[int64]:
    let out: list[int64] = []
    let waiting = [root]
    loop waiting.len() > 0:
        let node = waiting.remove(0)
        out.append(node.value)
        for kid in node.kids:
            waiting.append(kid)
    return out
""",
    "own-stack": """pure fn reversed(values: list[int64]) -> list[int64]:
    let stack = Stack()
    for value in values:
        stack.push(value)
    let out: list[int64] = []
    loop stack.values.len() > 0:
        out.append(stack.pop())
    return out
""",
    "chunks": """pure fn chunks(values: list[int64], size: int64) -> list[list[int64]]:
    let out: list[list[int64]] = []
    let chunk: list[int64] = []
    for value in values:
        chunk.append(value)
        if chunk.len() == size:
            out.append(chunk)
            chunk := []
    if chunk.len() > 0:
        out.append(chunk)
    return out
""",
    "generated-chunks": """pure fn chunks(values: list[int64], size: int64) -> Iterator[list[int64]]:
    let chunk: list[int64] = []
    for value in values:
        chunk.append(value)
        if chunk.len() == size:
            yield chunk
            chunk := []
    if chunk.len() > 0:
        yield chunk
pure fn sums(values: list[int64]) -> Result[list[int64], PipelineError]:
    let out: list[int64] = []
    for chunk in chunks(values, 2):
        let sum: int64 = 0
        for value in chunk:
            sum += value
        out.append(sum)
    return Ok(out)
""",
    "transposed": """pure fn transposed(rows: list[list[int64]]) -> list[list[int64]]:
    let out: list[list[int64]] = []
    for row in rows:
        let column: int64 = 0
        for value in row:
            if column == out.len():
                out.append([])
            out.get(column).append(value)
            column += 1
    return out
""",
    "flat": """pure fn flat(rows: list[list[int64]]) -> list[int64]:
    let out: list[int64] = []
    for row in rows:
        for value in row:
            out.append(value)
    return out
""",
    "split-in-two": """pure fn split(values: list[int64], limit: int64) -> tuple[list[int64], list[int64]]:
    let small: list[int64] = []
    let large: list[int64] = []
    for value in values:
        if value < limit:
            small.append(value)
        else:
            large.append(value)
    return (small, large)
pure fn ordered(values: list[int64]) -> list[int64]:
    let (small, large) = split(values, 10)
    small.sort()
    large.sort()
    return [...small, ...large]
""",
    "changed-by-callback": """pure fn change_all(values: list[int64], change: Callable[int64, int64] & {}) -> list[int64]:
    let out: list[int64] = []
    for value in values:
        out.append(change(value))
    return out
pure fn doubled(values: list[int64]) -> list[int64]:
    let factor: int64 = 2
    return change_all(values, lambda value => value * factor)
""",
    "local-helper": """pure fn squares(values: list[int64]) -> list[int64]:
    let out: list[int64] = []
    fn keep(value: int64) -> None:
        if not out.contains(value):
            out.append(value)
    for value in values:
        keep(value * value)
    return out
""",
    "fibonacci-with-memory": """fn fib(n: int64, known: map[int64, int64]) -> int64:
    if n < 2:
        return n
    if known.contains(n):
        return known.get(n, 0)
    let result = fib(n - 1, known) + fib(n - 2, known)
    known.set(n, result)
    return result
pure fn fibonacci(n: int64) -> int64:
    let known: map[int64, int64] = {}
    return fib(n, known)
""",
    "path-of-points": """pure fn moved(points: list[Point], dx: int64) -> list[Point]:
    let out: list[Point] = []
    for point in points:
        out.append(Point { ...point, x: point.x + dx })
    return out
""",
    "parsed-lines": """pure fn parse(lines: list[string]) -> Result[list[Item], string]:
    let out: list[Item] = []
    for line in lines:
        let parts = line.split(',')
        if parts.len() < 2:
            return Err('short line')
        out.append(item(parts.get(0), parts.get(1).len()))
    return Ok(out)
pure fn names(lines: list[string]) -> Result[list[string], string]:
    let found = try parse(lines)
    let out: list[string] = []
    for one in found:
        out.append(one.name)
    return Ok(out)
""",
    "swapped": """pure fn alternate(left: list[int64], right: list[int64]) -> list[int64]:
    let now = [...left]
    let next_one = [...right]
    let out: list[int64] = []
    loop now.len() > 0:
        out.append(now.remove(0))
        (now, next_one) := (next_one, now)
    return out
""",
    "pipeline": """pure fn even_squares(values: list[int64]) -> Result[list[int64], PipelineError]:
    let out: list[int64] = []
    for value in iter(values) |> filter(lambda n => n % 2 == 0) |> transform(lambda n => n * n):
        out.append(value)
    return Ok(out)
""",
}


@pytest.mark.parametrize("source", [pytest.param(source, id=name) for name, source in SOURCES.items()])
def test_a_common_function_is_pure(tmp_path, source: str) -> None:
    assert programs.errors(tmp_path, HEADER + source) == []


# docs/examples/02-intermediate/23-persistent-collections.sl
def test_a_persistent_collection_works_in_a_pure_function(tmp_path) -> None:
    source = """from std.data.collections import PersistentMap, PersistentSet, PersistentVector
pure fn moved(values: PersistentVector[int64]) -> int64:
    let other = values.append(3).set(0, 4).pop()
    return other.get(0) + (other.last() ?? 0) + other.to_list().len()
pure fn toggled(counts: PersistentMap[string, int64], key: string) -> PersistentMap[string, int64]:
    if counts.contains(key):
        return counts.remove(key)
    return counts.set(key, counts.get(key, 0) + 1)
pure fn same(names: PersistentSet[string]) -> bool:
    return names.add('a').remove('b').equals(names)
"""
    assert programs.errors(tmp_path, source) == []


def test_a_list_in_a_persistent_map_is_still_the_list_of_the_caller(tmp_path) -> None:
    source = """from std.data.collections import PersistentMap
pure fn bad(lists: PersistentMap[string, list[int64]], values: list[int64]) -> int64:
    let more = lists.set('a', values)
    more.get('a', []).append(1)
    return 1
"""
    assert [code for code, *_ in programs.errors(tmp_path, source)] == ["E0391"]
