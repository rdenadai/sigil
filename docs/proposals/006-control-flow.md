---
sep: 006
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-22
superseded-by:
categories: [fundamentals]
depends-on: []
related: [015, 028]
---
# Control Flow

> **Status:** implemented. Iterator values, tuples, maps, and Unicode strings
> use the runtime contracts defined by their linked proposals.

**Guide:** [Control Flow](../lang/01-basics/06-control-flow.md). **Example:** [`06-control-flow.sl`](../examples/01-basics/06-control-flow.sl).

## Overview

Sigil lowers `if`, `else if`, `else`, `loop`, `for`, `break`, and `continue`
through the full pipeline. Conditions must be `bool`; the analyzer rejects
non-boolean loop conditions and jump statements that escape their enclosing
loop. The codegen reuses a single `_loop_targets` stack to resolve `break`
and `continue` against the nearest enclosing loop.

## Syntax

```text
if_statement   = 'if', expression, ':', block,
                 { 'else', 'if', expression, ':', block },
                 [ 'else', ':', block ]
loop_statement  = 'loop', [ expression ], ':', block
for_statement   = 'for', binding, [ ',', binding ], 'in', expression, ':', block
binding         = identifier | '_'
```

A `loop` without a condition runs until `break` or a function return.
Conditional loops re-evaluate the condition before every iteration; a
condition that starts as `false` runs the body zero times.

## Semantics

### `loop`

```sigil
loop:
    body

loop condition:
    body
```

- `loop:` is infinite unless `break` or `return` exits the body.
- A `loop:` with no `break` that leaves it never ends normally, so a function
  that returns a value needs no `return` after it. Statements after it never run
  and are accepted, like those after a `return`. A `break` of an inner loop, and
  one that no path reaches, do not count. `loop true:` is the same as `loop:`; every
  other condition, such as a variable or a constant that is `true`, can end the loop.
- `loop condition:` re-evaluates `condition` before every iteration.
- The condition must have type `bool`. Truthiness conversion is not
  performed.
- `continue` jumps back to the condition recheck and re-evaluates it.
- `break` exits the nearest enclosing loop and resumes after the loop.
- A conditional loop whose condition is initially `false` executes zero
  times.
- Managed values allocated inside one body iteration are released on
  normal fallthrough, `continue`, and `break`.

### `for`

```sigil
for binding in iterable:
    body

for index, value in iterable:
    body

for key, value in entries:
    body

for (first, second) in iterable:
    body
```

`for` supports the following iterable categories with one or two bindings:

| Iterable | One binding | Two bindings |
|---|---|---|
| `RangeType` (`a..b`, `a..=b`, `range(n)`, `range(a, b)`, `range(a, b, s)`); integer element type only | current value | rejected |
| `array[T, N]` | element | `index, element` |
| `list[T]` | element | `index, element` |
| `set[T]` | element in insertion order | `index, element` in insertion order |
| `tuple[T, ...]` | element | `index, element` |
| `string` | `char` | `index, char` |
| `map[K, V]` | key | `key, value` |
| `Iterator[T]` | next element | `index, next element` |
| a class, protocol value, or type parameter with `iter(self) -> Iterator[Entry[K, V]]`, such as `SortedMap` | key | `key, value` |
| another class, protocol value, or type parameter with `iter(self) -> Iterator[T]` | as `Iterator[T]` | as `Iterator[T]` |

The index is an `int64`, as `len()` and the argument of `get()` are. A fixed tuple is not iterable
(`E0300`), and neither is a variadic tuple that holds `complex` values (`E0381`),
in a loop, in `iter`, in a pipeline stage, or in `yield from`.
String loops decode complete Unicode scalar values and never expose UTF-8
continuation bytes. `Iterator[T]` binding behavior is
specified by SEP 028; its two-binding form supplies a generated `int64` pull
index and the current element, not tuple destructuring. So `iter(m)` of a map gives
an `Entry` for one name, and an index with an `Entry` for two.

A loop over an object whose `iter` gives entries reads the key, or the key and the value,
from each entry of `iter`. A `MultiMap` gives each key once for one name, and one pair for
each value of a key for two. The entries come from `for entry in value.iter()`.

A loop over a map visits the entries in the order in which their keys were added. It
reads them from the map, without a list of the keys, and cannot fail.

A binding can also be a pattern of a `let`: `(name, age)`, `(name, _)`,
`(a, (b, c))`, `(first, ...rest)`, or `Point { x, y }`. Each element is taken apart
when the body starts, with the rules and the errors of `let` ([SEP-033](033-surface-ergonomics.md)),
and `_` leaves a part out. With two bindings either can be a pattern:
`for index, (name, age) in people`, or `for (x, y), color in pixels` where the keys of
the map are tuples. The clauses of a loop
([SEP-047](047-design-by-contract.md)) cannot name what a pattern binds.

A loop over an object calls its `iter` once and reads the iterator
([SEP-058](058-core-protocols.md#iteration)). An Iterator loop is fallible. Its enclosing function must return a compatible
`Result[..., PipelineError]` or `Result[..., Error]`; exhaustion is normal, while iterator failure is
propagated after releasing the current owned item and loop locals. A direct loop
over a collection, a range, or a string is not fallible.

A direct loop over a list, a set, or a map reads its next position in each step, also when
its body changed the collection: it visits what the body added at the end, and removing an
entry that the loop has passed moves the others, so it skips one. Loop over `m.keys()` to
change `m` in the loop. A loop in a generator that yields in its body, and an iterator,
report the change with `source_mutated`
([SEP-028](028-iterator-values-and-consumption.md#mutation-invalidation)).

`break` and `continue` target the nearest enclosing loop. The loop body
runs in a fresh lexical scope; bindings do not overwrite outer variables
after the loop exits. Two bindings reject iterables that cannot provide a
meaningful index/value pair.

Ranges use exclusive `..` and inclusive `..=`. Descending bounds iterate
downwards. The loop step is selected from the bounds (positive or
negative). A zero step traps with `llvm.trap`. The inclusive endpoint
range `2147483647..=2147483647` exits after a single iteration because
the next step would overflow.

### Jump targets

`break` and `continue` always target the nearest enclosing loop. The
analyzer rejects `break` or `continue` outside any loop and rejects jumps
that escape a function, local function, method, or lambda boundary. A
nested callable declared inside a loop body starts with its own loop
context; jumps inside that callable do not escape into the outer loop.

## Examples

```sigil
loop x > 0:
    if x == 2:
        x -= 1
        continue
    if x == 1:
        break
    x -= 1

for item in items:
    if item is None:
        continue
    print(item)

for index, value in values:
    if index == 0:
        continue
    print(value)

for name, age in {'ana': 31, 'bia': 27}:
    print(`{name}: {age}`)

for (name, age) in [('ana', 31), ('bia', 27)]:
    print(`{name}: {age}`)
```

The loop variable is a mutable binding inside the body. `break` exits the
loop; `continue` skips the remainder of the current iteration. The loop
collection is evaluated once at loop entry. Assigning the variable that named
it does not change the running loop, also in functions with effects and in
handler clauses.

## Edge cases

- A missing `:` or indented body is a parse error.
- A third binding in a `for` header is invalid.
- `break` and `continue` outside any loop are semantic errors.
- `else` must follow an `if` chain; `else if` is parsed as part of that
  chain.

## See also

- [Comments and layout](001-comments-and-layout.md) for indentation rules.
- [Ranges](010-ranges.md) for a common `for` iterable.
- [Collections](009-collections.md) for collection
  iteration.
- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Result and Try](018-result-and-try.md) for fallible Iterator loops.
- [Operators](004-operators.md) for conditions and assignment expressions.

## Revision history

### Update — 2026-12-28

- Added navigation from control flow to pattern matching and iterator loops.
