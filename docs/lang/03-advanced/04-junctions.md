# Junctions

**Status: implemented.** Member conversions without native lowering are
rejected during analysis. See
[SEP-019](../../proposals/019-junctions.md).

Junctions let you apply the same operation to several alternatives or
requirements. Use `any` to ask whether at least one member passes a test, or
`all` when every member must pass. Both hold ordered values.

## Test the Same Members With `any` and `all`

```sigil
fn any_positive(values: any[int32]) -> bool:
    return values > 0

fn all_positive(values: all[int32]) -> bool:
    return values > 0

fn main() -> None:
    let candidates: any[int32] = any(1, -2, 3)
    let failing_requirements: all[int32] = all(1, -2, 3)
    print(any_positive(candidates))
    print(all_positive(failing_requirements))
```

The comparison is applied to each member: `1 > 0` and `3 > 0` are true;
`-2 > 0` is false. The `bool` return type asks Sigil to combine those results.
With `any`, at least one true result is enough, so it prints `true`. With
`all`, one false result makes the whole test print `false`.

Those are the first two lines from
[`18-junctions.sl`](../../examples/03-advanced/18-junctions.sl). The same
program also shows that `if candidates > 0` narrows `candidates` inside the
branch to `any(1, 3)` without changing the original value outside it.

## Keep the Distributed Result

Not every operation produces a single answer. The same program evaluates
`any(1, 2) + any(10, 20)` as `any(11, 21, 12, 22)`: each member of the left
operand is added to each member of the right operand. `any[int32]` describes
the allowed member type, regardless of how many results it holds.

A result can be absent. `Option[any[string]]` holds a whole junction or `None`,
in a variable, a field, an argument or a return value:

```sigil
let labels: Option[any[string]] = tags.label()
```

## Supported Operations and Limits

Constructors, operators, calls, class member access, indexing, iteration,
boolean collapse, and direct-condition narrowing work for supported member
types. Empty junctions require an expected type. Protocol-backed fields and
methods are supported; method calls on nested junction receivers accept scalar
or junction arguments and omitted defaults independent of parameters and
`self`. Free calls, local closures, and constructors distribute too. Nested
results preserve their levels; multiple junction arguments form a Cartesian
product.
A junction can be in a field: `d.each.n` reads `n` of each member of `d.each`.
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
printable members can also be printed inside junctions. `string(value)` and
`` `{value}` `` give the same text.
Stored `range[byte]`, `range[int8]`, `range[int32]`, and `range[int64]` values
and compatible `Callable[...]` members are also supported. Calling a junction
of callables distributes across its members and ordinary junction arguments.

[Previous: Result](03-result.md) | [Advanced](README.md) | Next: [Custom literals](05-custom-literals.md)

Designed in: [SEP-019: Junctions](../../proposals/019-junctions.md).
