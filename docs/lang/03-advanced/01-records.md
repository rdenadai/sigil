# Records

**Status: implemented.** See [SEP-016](../../proposals/016-records.md).

Use a record to group related data under named fields. A person or a sensor
reading is a useful record when the program needs its data as a value, without
the methods, inheritance, or separate identity of a class.

## Name Fields and Supply Defaults

```sigil
record Person:
    name: string
    age: int32 = 0
    active: bool = true

let p: Person = Person { name: 'Ana', age: 30 }
let q: Person = Person { name: 'Bia' }
```

`p.age` is `30`; `q.age` is `0` because `q` omits that field. Both records use
the default `true` for `active`. Records are immutable and compare by their
field values. `q` therefore compares equal to
`Person { name: 'Bia', age: 0, active: true }`. A default cannot build the same
record without that field, because it would never end (error `E0379`).

A field with a default can leave out its type, as in `retries = 3` or
`origin = Point {}`, and takes the type of the default. Such a default sees what
is declared in the module: functions, records and enums anywhere, and constants
and variables above the record. It is still evaluated for each value that leaves
the field out.

Run [`15-records.sl`](../../examples/03-advanced/15-records.sl) to see both
constructions and the equality check:

```text
Ana: 30
Bia: 0
true
```

The [temperature monitor](../temperature-monitor.md#3-validate-each-sensor-reading)
uses a record to keep each reading's sensor name and temperature together.

A field can have the name of a reserved word, as many documents need: `type: string`, and
`Event { type: 'push' }`. No variable can have that name, so taking the record apart needs another
one: `let Event { type: kind } = event`.

## Spread and Destructure Records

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

## Records in Collections and Protocols

Generic records can be [protocol values](../../examples/03-advanced/15b-generic-records-as-protocol-values.sl).
`<` needs [`@derive(Comparable)`](02-protocols.md#derived-methods), which compares the fields in order.
`+` and `-` need [`@derive(Addable, Subtractable)`](02-protocols.md#arithmetic), which work field by field.
[`@derive(Default)`](02-protocols.md#values-that-a-type-creates) gives `Point.default()`.

Records with hashable fields can be [map keys or set elements](../../examples/03-advanced/15c-hashable-record-keys.sl).
A field can have the type `None`, as in a `Reply[None]` of a generic record: it holds the only value,
and a call that returns nothing can give it.
Collection fields are [copied and frozen](../../examples/03-advanced/15d-record-collection-immutability.sl)
on construction, so mutating the original collection does not change the
record. A field can also hold a union whose members are records, tuples, or
options; construction freezes the active member, as
[`15e-union-members.sl`](../../examples/03-advanced/15e-union-members.sl) shows.
For a list or map that changes often, use a
[persistent collection](../std/data/collections.md#in-a-record-or-a-tuple): each new
record then shares what did not change instead of copying it.

## Union Types

A value of `Union[int32, string]` is one of its members. The compiler written in
Sigil, the default one, also reads `int32 | string`, which means exactly the same:
a chain `A | B | C` is one union of three members. Both spellings stay valid, can
meet in one type and across modules, and `sigilc fmt` keeps the one you wrote.

```sigil
fn show(value: int32 | string) -> string:
    return match value:
        n: int32 => `{n}`
        s: string => s
```

The bar binds last: `map[string, list[A] | B]` has two arguments, and in
`-> A | B & {Blocking}` the effect belongs to the function. A bar in a value is
still the bitwise or. Write `Union[...]` in the two places where a bare name can
be a value: after `is`, and in the type arguments of a call, as in
`same[Union[Circle, Square]](shape)`. See
[SEP-119](../../proposals/119-union-type-syntax.md) and
[`15j-union-syntax.sl`](../../examples/03-advanced/15j-union-syntax.sl).

A union field or class field also accepts a narrower union. A nested union such
as `Union[int32, Union[string, bool]]` is the same type as
`Union[bool, int32, string]`, and a union cannot include `None`; use `Option`
for an absent value. `Union[...]` needs no parentheses as a return type.
A union stores a `complex` member by value, so such a union can also be a
list element, set element, or map key.

A record contains the values of its small fields. A large field, such as a record
that holds several records, is allocated once and shared by all copies of the
record, because it cannot change. Records can therefore nest deeply. The
exception is a field whose type contains `complex`: it is always copied, so many
levels of several such fields become large and slow to compile.

[Advanced](README.md) | Next: [Protocols](02-protocols.md)

Designed in: [SEP-016: Records](../../proposals/016-records.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md), [SEP-119: Union Type Syntax](../../proposals/119-union-type-syntax.md).
