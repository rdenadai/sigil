# `std.json`: JSON

**Status: partial.** The type `Json` works. The functions that read and write a text are not
there yet.

A JSON document is made of ordinary maps and lists. `Json` is the type of a value in it:

```sigil
from std.json import Json

fn main() -> None:
    let order: map[string, Json] = {
        'id': 7,
        'paid': true,
        'note': None,
        'tags': ['new', 1.5],
        'address': {'city': 'Rio', 'number': 10},
    }
    order.set('id', 8)
    print(order)
```

Run [`27-json-values.sl`](../../examples/02-intermediate/27-json-values.sl) for a complete program.

## Reading and changing a field

`get` and `set` are those of every map. `get(key)` gives `None` for a field that is missing:

```sigil
from std.json import Json

fn main() -> None:
    let person: map[string, Json] = {'name': 'Ana', 'age': 41}
    print(`Hello, {person.get('name')}!`)
    let age = person.get('age')
    if age is int64:
        person.set('age', age + 1)
    print(person.get('email', 'no email'))
```

## The type `Json`

`Json` is equal to `Option[Union[bool, int64, float64, string, list[Json], map[string, Json]]]`:

| JSON | Sigil |
|---|---|
| object | `map[string, Json]` |
| array | `list[Json]` |
| string | `string` |
| number | `int64` or `float64` |
| `true`, `false` | `bool` |
| `null` | `None` |

It follows the rules of an [`Option` and a `Union`](../02-intermediate/07-match.md).
A `match` or `is` finds the type that a value has:

```sigil
from std.json import Json

fn describe(value: Json) -> string:
    return match value:
        None => 'nothing'
        flag: bool => `the flag {flag}`
        number: int64 => `the number {number}`
        real: float64 => `the real {real}`
        text: string => `the text {text}`
        items: list[Json] => `{len(items)} items`
        fields: map[string, Json] => `{len(fields)} fields`
```

A value whose type fits a part of the union becomes a `Json` where one is expected: an
`int32`, a `list[string]`, a `map[string, int64]`, an `Option[string]`.

Two `Json` can be compared with `==`. To compare one with a plain value, take the value out
first, as `describe` does. A `Json` has no order and cannot be a map key.

A map or a list can hold itself, as after `order.set('self', order)`. Printing, copying, or
comparing such a value ends the program with `Runtime error: stack overflow`. So does a value of
many thousands of levels; 10,000 fit.

[Standard library](README.md)

Designed in: [SEP-063: JSON](../../proposals/063-json.md).
