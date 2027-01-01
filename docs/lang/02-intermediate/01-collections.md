# Collections

**Status: implemented.** See [SEP-009](../../proposals/009-collections.md).

Choose a collection based on how the program finds an item: by position in a
list, by key in a map, or by membership in a set. Use an array when the length
belongs in the type or a tuple when positions can hold different types. Sigil
can infer element types from values, and collections can hold other collections.

| Collection | Shape | Typical literal |
|---|---|---|
| List | Variable-length sequence | `[1, 2, 3]` |
| Array | Fixed-length sequence | `![1, 2, 3]` with `array[int32, 3]` |
| Tuple | Fixed heterogeneous sequence | `(1, 'one')` |
| Set | Unique values | `{1, 2, 3}` with `set[int32]` |
| Map | Key/value association | `{1: 'one'}` with `map[int32, string]` |

## Which One to Use

The collections above are part of the language. Others come with the standard library, and numbers in rows and
columns have a type of their own.

| You need | Use |
|---|---|
| a sequence that grows | `list` |
| a fixed length, or a different type at each position | `array`, tuple |
| unique values, or a value for each key | `set`, `map` |
| a queue, priorities, sorted keys, several values for a key, a cache, or older versions | [`std.data.collections`](../std/data/collections.md) |
| arithmetic on numbers in one or more dimensions | [`Matrix[T]`](11-matrices.md) |

A literal that mixes types infers a union of them: `[1, 'two', true]` has
type `list[Union[bool, int32, string]]`. Union values in the literal add their
members to that one union instead of nesting it. The order of the elements does
not matter, and a type that converts to another one is left out: `['a', 5, wide]`
with an `int64` is a `list[Union[int64, string]]`. An integer stays beside a float
that could round it, such as an `int64` beside a `float64`
([SEP-009](../../proposals/009-collections.md) has the rule). A union cannot hold
`None`, so `[1, None]` needs a declared type such as `list[Option[int32]]`. A member of a
union counts too: `let found: Union[list[Option[int32]], string] = [1, None]`.

With a declared type, each number takes it: in `let sizes: list[int8] = [size(), 9]` the 9
is an `int8`. Without one, `[size(), 9]` is a `list[int32]`.

Map keys and set elements must be hashable; records can be keys when their
fields are hashable. A list, a set or a map can change, so it is not accepted. Use
a tuple, such as `set[tuple[int32, int32]]`. An object can be a key. It is found by
identity, or by the methods `equals` and `hash` of its class: see
[Equality and hashing](../03-advanced/02-protocols.md#equality-and-hashing).

## Empty Literals

An empty `[]` or `{}` has no elements to tell the compiler its type. It takes the
type its position declares, such as a parameter, a return type, or the fallback
of `map.get`. Without a declaration, it takes the type of the values beside it:

```sigil
fn main() -> None:
    let text = 'red,green'
    let found = text == '' ? [] : text.split(',')
    let rows = [[], [1, 2], []]
    let scores = [{}, {'ana': 9}]
    print(found)
    print(rows)
    print(scores)
```

`found` is a `list[string]`, `rows` is a `list[list[int32]]`, and the `{}` in
`scores` is a map. The same works for the arms of a `match`, both sides of `??`
and `==`, and the arguments of a generic function.

When nothing decides, the compiler reports error `E0373`, and you declare the
type: `let names: list[string] = []`. See
[`08h-empty-literals.sl`](../../examples/02-intermediate/08h-empty-literals.sl).

## Look Up a Position or a Key

```sigil
fn main() -> None:
    let values: list[int32] = [7]
    values.append(35)
    let counts: map[int32, int32] = {1: 10}
    counts.set(2, 20)
    print(values.get(0))
    print(values.get(1))
    print(counts.get(2, 0))
```

These calls print `7`, `35`, and `20` on separate lines. `append` adds `35` at
position 1, because the first list position is 0. The map call uses `2` as a
key; the second argument, `0`, is the value to return if the key is missing.

**A wrong position is a mistake in the program. A missing key is an answer.** Every
collection follows this rule:

| You ask by | Calls | When it is not there |
|---|---|---|
| position, in a list, an array, or a tuple | `get(index)`, `set`, `insert`, `remove` | the program stops, with the position and the length |
| key, in a map | `get(key)`, `remove(key)` | `None` |
| value, in a set | `remove(value)`, `value in items` | `false` |
| the end, in a list | `pop()` | `None` |

`get` takes a fallback in both cases. `row.get(index, 0)` is for a position that can be
outside, such as the neighbor of the first element:

```sigil
fn main() -> None:
    let stock = {'pen': 3}
    print(stock.get('pen'))         # 3
    print(stock.get('ink'))         # None
    print(stock.get('ink', 0))      # 0

    let row = [10, 20]
    print(row.get(5, 0))            # 0
    print(row.get(-1, 0))           # 0: a position does not count from the end
```

The fallback is computed also when it is not needed. If that is expensive, write
`stock.get('ink') ?? count_again()`. See
[`08j-get-and-remove.sl`](../../examples/02-intermediate/08j-get-and-remove.sl).

When the values of a map are an `Option` themselves, `get(key)` gives one of them:

```sigil
fn main() -> None:
    let nicknames: map[string, Option[string]] = {'Caio': 'Cacá', 'Bia': None}
    print(nicknames.get('Caio'))    # Cacá
    print(nicknames.get('Ana'))     # None
```

A missing key and a key with the value `None` then look the same. `'Bia' in nicknames`
tells them apart. `nicknames.get('Caio') == 'Cacá'` is true, and false for a missing key.

See [`08a-collection-operations.sl`](../../examples/02-intermediate/08a-collection-operations.sl)
for both operations, or the
[temperature series](../temperature-monitor.md#2-filter-a-series) to build a
new list from a filter.

## Current Operations

| Type | Available now | Current limitation |
|---|---|---|
| `array[T, N]` | `len()`, `get(index)`, `get(index, fallback)`, `set(index, value)`, `contains(value)`, direct iteration | Length is fixed at compile time, by a literal or a [`comptime`](../04-expert/18-comptime.md) value. |
| `list[T]` | `append(value)`, `len()`, `get(index)`, `get(index, fallback)`, `set(index, value)`, `insert(index, value)`, `remove(index)`, `pop()`, `pop_first()`, `contains(value)`, `search(value)`, `sort()`, `sort(by=..., descending=true)`, `reverse()`, `clear()`, direct iteration | `sort` needs elements [with an order](../03-advanced/02-protocols.md#order): numbers, characters, strings, tuples of them, or objects with `compare`. `contains(value)` is `value in items`, for every element type with `==`. |
| `set[T]` | `len()`, `contains(value)`, `add(value)`, `remove(value)`, `clear()`, direct iteration | Elements have no index, so there is no `get` or `append`. |
| `map[K, V]` | `get(key)`, `get(key, fallback)`, `set(key, value)`, `contains(key)`, `contains(value, by=MapPart.Value)`, `remove(key)`, `keys()`, `values()`, `len()`, `clear()`, `iter(value)`, direct iteration | `for key in map` and `for key, value in map` go in the order of insertion; `iter` yields `Entry[K, V]` values. `in` tests keys. |
| `tuple[...]` | Fixed tuples include `()`, `(value,)`, and [destructuring with `...rest`](../../proposals/033-surface-ergonomics.md); nonempty variadic tuples support `(head, ...tail)`, `(...rest,)`, `len()`, `get(index)`, `get(index, fallback)`, `contains(value)`, `iter(value)`, and direct iteration; `==` and `!=` compare elements in order | A variadic tail has type `Option[tuple[T, ...]]`. A fixed tuple cannot be iterated. |

### List Methods

`pop` returns an `Option`, because the list can be empty. The methods that take
an index stop the program when the index is out of range: they print the index,
the length and the position of the call to stderr and exit with status 1.

`insert` and `remove` move every element after the index, so both take longer
as the list grows. A loop that takes values from the front is a queue: a
[`Deque`](../std/data/collections.md#deque) does that in constant time.

```sigil
fn main() -> None:
    let names: list[string] = ['Bia', 'Ana']
    names.insert(1, 'Caio')
    names.sort()
    print(names)
    print(names.remove(0))
    print(names.pop() ?? 'empty')
```

This prints `[Ana, Bia, Caio]`, `Ana`, and `Caio`.

`sort` takes two arguments, and both can be left out:

```sigil
fn main() -> None:
    let words = ['pear', 'fig', 'plum', 'apple']
    words.sort(by=lambda word => word.len(), descending=true)
    print(words)
    words.sort(by=lambda word => (word.len(), word))
    print(words)
    words.sort()
    print(words.search('pear'))
```

This prints `[apple, pear, plum, fig]`, `[fig, pear, plum, apple]`, and `2`.

- `by` gives the value to sort by, which needs an order; the elements then need none. It runs once
  for each element, performs no effect, and cannot change the list. A tuple sorts by one thing and
  then by another.
- `descending=true` puts the largest one first.
- Elements that are equal in order stay as they were, also with `descending`.

`search(value)` gives the first position of a value in a **sorted** list as an `Option[int64]`. It
halves the list at each step, so it is much faster than a loop. In a list that is not sorted, it can
miss a value that is there.

`pop_first()` takes out the first element, as `pop()` does with the last one. It moves all others,
which is slow for a long list. For a queue, take a
[`Deque`](../std/data/collections.md#deque).

See [`08e-list-methods.sl`](../../examples/02-intermediate/08e-list-methods.sl).

### Set Methods

`add` and `remove` return whether they changed the set, so a program can count
the new values without a separate `contains`:

```sigil
fn main() -> None:
    let seen: set[string] = {}
    for word in ['a', 'b', 'a']:
        if seen.add(word):
            print(word)
```

This prints `a` and `b`. A set keeps the order in which its values were added. See
[`08f-set-methods.sl`](../../examples/02-intermediate/08f-set-methods.sl).

### Map Methods

`remove` returns the value that the key had, or `None` when the key was absent.
`for name, count in stock` visits the entries. `keys` and `values` return new lists, so a loop
over `keys()` can change the map:

```sigil
fn main() -> None:
    let stock: map[string, int32] = {'pen': 0, 'ink': 4, 'pad': 0}
    for name in stock.keys():
        if stock.get(name, 0) == 0:
            stock.remove(name)
    print(stock)
```

This prints `{ink: 4}`.

`key in m` and `m.contains(key)` test the keys of a map, as in Python. To test
the values, write `m.contains(value, by=MapPart.Value)`. The argument of `by` must
be written as `MapPart.Key` (the default) or `MapPart.Value`; any other argument,
such as a variable, is a compile-time error (`E0344`). `MapPart` is an enum that
needs no import. The needle has the key type, or
the value type with `by=MapPart.Value`. A search by value reads every entry; a search
by key does not.

```sigil
fn main() -> None:
    let ages: map[string, int32] = {'ana': 31, 'bia': 27}
    print('ana' in ages)                         # true
    print('eva' not in ages)                     # true
    print(ages.contains(27, by=MapPart.Value))   # true
```

Here `31 in ages` does not compile, because `int32` is not the key type. See
[`08g-map-methods.sl`](../../examples/02-intermediate/08g-map-methods.sl) and
[SEP-009](../../proposals/009-collections.md#map-operations).

### Objects and Collections Inside Collections

A collection holds the value itself, not a copy. An object in a list is the same
object that your variable refers to:

```sigil
class Task:
    pub done: bool = false

    pub fn finish(self) -> None:
        self.done := true

fn main() -> None:
    let task = Task()
    let today = [task]
    today.get(0).finish()
    print(task.done)               # true
    print(today.get(0) is task)    # true
```

This also makes trees possible: a class can have a field such as
`steps: list[Task]`. See
[`08i-shared-objects.sl`](../../examples/02-intermediate/08i-shared-objects.sl).
[`clone(today)`](../03-advanced/02-protocols.md#copies) copies the list and its objects.

The same holds for a list, set, or map inside another collection. Changing the list that `get` returns changes the list in the map, which
makes grouping by key short:

```sigil
fn main() -> None:
    let groups: map[int64, list[string]] = {}
    for word in ['ant', 'wasp', 'bee']:
        if not groups.contains(len(word)):
            groups.set(len(word), [])
        groups.get(len(word), []).append(word)
    print(groups)
```

This prints `{3: [ant, bee], 4: [wasp]}`. The same holds for `set`: after
`groups.set(key, inner)`, a change to `inner` is visible through `groups`.

Tuples and records are different, because they never change: they keep a frozen
copy. A change to a frozen list stops the program with `cannot change a frozen
list`, and a write to a field of a frozen object with `cannot change a frozen
object`. See [SEP-009](../../proposals/009-collections.md#shared-elements).

A program that needs the old version after a change, such as an undo history, can
use the [persistent collections](../std/data/collections.md) instead of copying lists,
sets, or maps.

## Conversion

**Status: implemented.** See [SEP-009](../../proposals/009-collections.md#implicit-conversion).

You can pass a collection where a wider element type is expected. Sigil copies
it and converts each element, so the two collections are independent:

```sigil
fn main() -> None:
    let small: list[int32] = [3, 4]
    let wide: list[int64] = small
    small.append(5)
    print(wide)
```

This prints `[3, 4]`. When the types are equal there is no copy: both names refer
to the same collection. In a loop, convert a large collection once and reuse the
result, because each conversion copies every element. See
[`08d-collection-conversions.sl`](../../examples/02-intermediate/08d-collection-conversions.sl).

Keys must stay different after a conversion. A `set[int64]` is not accepted as a
`set[float64]`, because two large integers can become the same floating-point
number. Convert each key with an explicit cast, such as `float64(key)`.

## Printing and Iteration

`print` accepts arrays, lists, sets, maps and tuples, nested to any depth, when
the innermost values are numbers, booleans, characters or strings. For example,
`map[string, list[int32]]` prints as `{a: [1, 2]}`. Tuples print in
parentheses: `(1, a)`, a one-element tuple as `(1,)`, and the empty tuple as
`()`. A collection of records,
classes, options or results does not compile in a `print`.
A tuple can hold `complex` values. A list, set, array, or map cannot: it is a
compile-time error (`E0381`). A `tuple[complex, ...]` cannot be the source of a
loop, `iter`, or a pipeline stage, which gives the same error.

Arrays, lists, sets, and variadic tuples can be consumed by `for`. Ranges and
strings have their own iteration rules. `for key in map` visits the keys of a map, and
`for key, value in map` its keys and values; `iter(map)`, and a pipeline over a map, yield
immutable entries with `key` and `value`. Changing a collection while an iterator
reads it is an error of that iterator; see
[Iterators](../04-expert/07-iterators.md#reuse-a-source-or-continue-a-cursor).
[`08b-collection-iteration-and-control-flow.sl`](../../examples/02-intermediate/08b-collection-iteration-and-control-flow.sl)
loops over each kind of collection.

See [`08c-collection-lifetimes.sl`](../../examples/02-intermediate/08c-collection-lifetimes.sl)
for aliases and returned collections, and
[`08-collections.sl`](../../examples/02-intermediate/08-collections.sl)
for examples of each collection literal.

## Combine Lists

List spread inserts the elements of another list instead of adding that list
as one nested element. In `[first, ...more, last]`, Sigil evaluates and copies
each contribution into the new list from left to right. The
source can also be a set, an array, a `tuple[T, ...]`, a string, or a range, and an
[object or an iterator](../03-advanced/02-protocols.md#iteration) in a function that
returns `Result[..., PipelineError]` or `Result[..., Error]`. The
elements join the type of the new list like the elements beside them: a
`list[int32]` in `[...numbers, 'text']` gives a `list[Union[int32, string]]`, and
its elements convert to `int64` in a `list[int64]` destination. See
[SEP-033](../../proposals/033-surface-ergonomics.md) and
[`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

## Memory

A collection is freed when nothing refers to it any more. There is nothing to
release by hand.

[Intermediate](README.md) | Next: [Ranges](02-ranges.md)

Designed in: [SEP-009: Collections and Generic Types](../../proposals/009-collections.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md), [SEP-079: One Rule for `get` and `remove`](../../proposals/079-one-rule-for-get-and-remove.md), [SEP-080: More Collections](../../proposals/080-more-collections.md).
