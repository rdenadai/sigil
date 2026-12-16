# Records

Named record literals support spread from the same specialized nominal type:
`Config { ...base, port: 443 }`. Contributions are evaluated once from left to
right; the last contribution to each field wins. A spread supplies all fields,
so defaults are not evaluated for those fields. See
[SEP-033](../../proposals/033-surface-ergonomics.md).

Record patterns can bind the remaining fields into an explicitly named record
type: `let Config { host, ...rest: ServerSettings } = config`. The destination
must declare exactly the remaining fields with identical resolved types;
defaults are not evaluated during projection. `..._` discards the remainder.
This is implemented for declarations, assignment, and `match`; see
[SEP-033](../../proposals/033-surface-ergonomics.md) and
[`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

**Status: implemented.** See [SEP-016](../../proposals/016-records.md).

Records are named structural values made from fields. They are useful when a
class does not need identity, methods, or inheritance. Generic records can be
used as protocol values; records can also be hashable when their fields are
hashable.

```sigil
record Point:
    x: int32
    y: int32

fn main() -> int32:
    let point = Point { x: 2, y: 3 }
    return point.x + point.y
```

Fields are initialized by name with `field: value`. Fields with defaults may be
omitted. Records compare structurally, and collection fields follow the record
immutability rules rather than becoming mutable aliases by accident. See the runnable record
programs [`15-records.sl`](../../examples/03-advanced/15-records.sl) through
[`15d-record-collection-immutability.sl`](../../examples/03-advanced/15d-record-collection-immutability.sl).

[Advanced](README.md) | Next: [Protocols](02-protocols.md)
