# Planned Features

**Status: reserved.** None of this works yet. The compiler refuses the keywords on
this page, so that no program uses them for something else.

Accepted designs without reserved syntax, such as sum types and contracts, are in
the [proposal index](../../proposals/README.md#sep-index).

## Regions and Cleanup

A region gives temporary resources a common end. `defer` runs cleanup when the
region ends, and `errdefer` only when it ends with an error:

```sigil
region scratch:
    defer log('releasing scratch')
    errdefer log('processing failed')
    let buffer = load(path)
```

Until then, use [`finally`](../03-advanced/03-result.md#recover-locally-or-inspect-the-result).
The design is in [SEP-024](../../proposals/024-regions.md), and
[`22-regions-and-defer.sl`](../../examples/04-expert/22-regions-and-defer.sl) shows
it in a program.

## Linear and Affine Values

A value of a `linear` class must be finished exactly once, and one of an `affine`
class at most once. The compiler can then reject a transaction that is never
committed, or committed twice:

```sigil
linear class Transaction:
    pub fn commit(consume self) -> Result[None, DbError]:
        ...
    pub fn rollback(consume self) -> None:
        ...
```

The words also go on a variable, for a value of an ordinary type:

```sigil
affine let file = try fs.create('out.txt')
try file.close()
file.write('more')     # error: `file` was consumed by `close`
```

The design is in [SEP-025](../../proposals/025-linear-types.md), and
is waiting for approval. The example
[`23-linear-types.sl`](../../examples/04-expert/23-linear-types.sl) shows the
form on a variable.

## Hot Reload

A `reloadable` function can be replaced while the program runs, and a `live`
variable keeps its value when that happens:

```sigil
live const cache: map[string, int32] = {}

reloadable fn lookup(key: string) -> int32:
    return cache.get(key, 0)
```

The design is in [SEP-026](../../proposals/026-hot-reload.md), and
[`24-hot-reload.sl`](../../examples/04-expert/24-hot-reload.sl) shows it in a
program.

## Hygienic Macros

**Status: proposed.** The design is under discussion.

A macro is a template for code. The compiler replaces each use with the template,
filled in with the code the caller wrote, before it checks types:

```sigil
macro fn unless(condition, body):
    if not $condition:
        $body

unless n > 0:
    print('not positive')
```

Names in the template and names in the caller's code never mix. That is what
"hygienic" means. Until then, use a function, a
[decorator](../02-intermediate/06-decorators.md), or
[generics](../03-advanced/06-generics.md).

The design is in [SEP-027](../../proposals/027-macros.md), and
[`25-macros.sl`](../../examples/04-expert/25-macros.sl) shows the reserved syntax.

[Previous: Shared memory](11-shared-memory.md) | [Expert](README.md) | [Language guide](../README.md)

Designed in: [SEP-024: Regions and Cleanup](../../proposals/024-regions.md), [SEP-025: Linear and Affine Values](../../proposals/025-linear-types.md), [SEP-026: Hot Reload](../../proposals/026-hot-reload.md), [SEP-027: Hygienic Macros](../../proposals/027-macros.md).
