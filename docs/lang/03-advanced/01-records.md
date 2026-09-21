# Records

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
