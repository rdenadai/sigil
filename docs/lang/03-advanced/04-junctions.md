# Junctions

**Status: implemented.** Member conversions without native lowering are
rejected during analysis. See
[SEP-019](../../proposals/019-junctions.md).

Junctions are designed as ordered runtime values. `any` and `all` distribute
operations over their members and differ when boolean results collapse: `any`
uses OR and `all` uses AND. Type arguments list allowed member types; they do
not set the number of members.

```sigil
let candidates: any[int32] = any(1, -2, 3)
let mixed: any[int32, string] = any(1, 'x')
let result: any[int32] = any(1, 2) + any(10, 20)
```

Constructors, operators, calls, class member access, indexing, iteration,
boolean collapse, and direct-condition narrowing work for supported member
types. Empty junctions require an expected type. The runnable example
[`18-junctions.sl`](../../examples/03-advanced/18-junctions.sl) covers the
current pipeline behavior. Protocol-backed fields and methods are supported;
method calls on nested junction receivers accept scalar or junction arguments
and omitted defaults independent of parameters and `self`. Free calls, local
closures, and constructors distribute too. Nested results preserve their
levels; multiple junction arguments form a Cartesian product.
Junction field access supports classes, records, protocols, and map iterator
entries (`.key` and `.value`). Method calls support classes, protocols, and
read-only collection operations, including calls after a field read. Direct
field writes accept temporary junction receivers. Distributed record members
cannot be passed to protocol parameters. Mutating collection methods
such as `append` and `set` are rejected
during analysis; other unsupported receiver kinds are rejected too. Postfix
`++` and `--` replace only a mutable junction identifier, qualified module
global, or direct mutable class/protocol field, leaving other aliases
unchanged.
Chained writes through class fields update the original junction's members,
including class-valued fields exposed by protocols and protocol-valued class
fields. Writing a separately projected field junction updates only its
snapshots.
Retyping a class junction as a protocol junction creates mutable snapshots;
writes to them leave the source junction unchanged.
Snapshotting a cyclic class graph fails at runtime.
Numeric class and protocol fields also accept compound writes such as `+=`;
the right-hand expression runs once and the result is a junction of updated
values. Compound writes to `Option` fields trap if a member holds `None`.
Writes through nested junction receivers update each level while preserving
its `any` or `all` mode.
Supported member conversions include numeric values inside `Option`, `Result`,
fixed tuples, frozen list, set, array, and map snapshots, and iterator adapters.
Iterator adapters share the source cursor's consumption state. Fixed tuples of
printable members can also be printed inside junctions.
Stored `range[byte]`, `range[int8]`, `range[int32]`, and `range[int64]` values
and compatible `Callable[...]` members are also supported. Calling a junction
of callables distributes across its members and ordinary junction arguments.

[Previous: Result](03-result.md) | [Advanced](README.md) | Next: [Custom literals](05-custom-literals.md)
