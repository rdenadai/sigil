# Protocols

**Status: implemented.** See [SEP-017](../../proposals/017-protocols.md).

Protocols describe required behavior without prescribing storage. A type can
provide a protocol witness by implementing its required methods. Generic
protocols may have associated types and separate specializations.

```sigil
protocol Display:
    fn display(self) -> string:
        ...

fn show[T: Display](value: T) -> string:
    return value.display()
```

## Migrating older declarations

A protocol method may still be written as a bare signature, but the preferred
form adds a colon and an indented `...` or `pass`. Implementation methods do not
change.

```sigil
# Before
protocol Display:
    fn display(self) -> string

# After
protocol Display:
    fn display(self) -> string:
        ...
```

The complete rules for witness lookup and dynamic dispatch are exercised by
[`16-protocols.sl`](../../examples/03-advanced/16-protocols.sl) and
[`16b-generic-protocol-specializations.sl`](../../examples/03-advanced/16b-generic-protocol-specializations.sl).

## Rules

- A protocol lists behavior; it does not add fields to conforming values.
- A generic bound such as `T: Display` lets a function call the required
  operations on `T`.
- A protocol value can use a generic record or class as its witness when the
  required members match.
- Associated types and specialized witnesses are distinct per concrete type;
  see the second corpus example for that case.
- A collection literal can mix classes when its declared element type is a
  protocol: `let items: list[Display] = [Box(1), Tag('z')]` checks each class
  against `Display`. The same holds for sets, map values, arrays, arguments and
  return values.
- A record or class converts to `Option[P]` for a protocol `P` the same way it
  converts to `P`: `let found: Option[Display] = Box(1)`.
- `==` on two protocol values compares records by content and classes by
  identity. A record and a class are never equal. Sets, map keys and `in` use
  the same rule, so equal records count once.
- Membership works the same way in every form. `x in items` and
  `items.contains(x)` accept a protocol value, or a record or class that
  satisfies the element protocol, for lists, sets, arrays and map keys.
- A protocol cannot be a `Union` member: `Union[Display, int32]` is rejected.
  Use the record or class types themselves as members.

[Previous: Records](01-records.md) | [Advanced](README.md) | Next: [Result](03-result.md)
