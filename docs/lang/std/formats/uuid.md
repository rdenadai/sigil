# `std.formats.uuid`: UUIDs

**Status: implemented.**

`std.formats.uuid` makes names that no other program gives, for the rows of a database, for
requests, and for files. Nobody has to count, or to ask a server for the next number.

```sigil
import std.formats.uuid as uuid
from std.formats.uuid import Uuid

record User:
    id: Uuid
    name: string

fn main() -> Result[None, Error]:
    let ana = User { id: uuid.v7(), name: 'Ana' }
    print(ana.id)                                       # 019b5476-3c0e-7a52-9f0d-6c1e4b7a2d90

    let given = try uuid.parse('{550E8400-E29B-41D4-A716-446655440000}')
    print(given)                                        # 550e8400-e29b-41d4-a716-446655440000
    print(uuid.version(given))                          # 4
    return Ok(None)
```

Run [`32-uuids.sl`](../../../examples/02-intermediate/32-uuids.sl) for a complete program.

## `Uuid`

```text
type Uuid = string where is_uuid(value)
```

An `Uuid` is a `string` of 36 characters in lower case that is known to be right. It
prints, compares, and sorts as a text, is a key of a map, and goes to another worker or
into JSON.

It is a [refinement type](../../04-expert/15-refinement-types.md): the compiler checks a
literal, and a plain `string` needs `parse` before it goes where an `Uuid` is expected.

```sigil
const SHOP: Uuid = '0b0c9b1e-6f0a-4f3b-8a53-1d4f0f8c2a77'
```

## Making one

```text
fn v4() -> Uuid
fn v7() -> Uuid
fn v5(namespace: Uuid, name: string) -> Uuid
fn v3(namespace: Uuid, name: string) -> Uuid
```

| Function | Makes |
|---|---|
| `v4` | a random one |
| `v7` | a random one that begins with the time, so newer ones sort later. The choice for the rows of a database |
| `v5` | one made from a name: the same name in the same namespace always gives the same one |
| `v3` | the same with MD5, for systems that already use it |

A namespace is any `Uuid`. `DNS`, `URL`, `OID`, and `X500` are the ones that everybody
uses:

```text
const DNS: Uuid
const URL: Uuid
const OID: Uuid
const X500: Uuid
```

```sigil
print(uuid.v5(uuid.URL, 'https://example.com'))   # 4fd35a71-71ef-5a55-a9d9-aa75c889a6d0
```

- **`v7` shows when it was made.** Use `v4` when nobody should know.
- **A UUID is not a password.** It names something, and does not prove that somebody may
  see it. For a secret, use [`random.secure_bytes`](../numbers/random.md).
- The ones that one thread makes with `v7` always grow, also in the same millisecond and
  when the clock goes back. Between threads and computers, the order is that of their
  clocks.
- The random bits come from the system. If it has none, the program ends.

## Reading one

```text
fn parse(text: string) -> Result[Uuid, UuidError]
fn version(id: Uuid) -> int32
fn to_bytes(id: Uuid) -> list[byte]
fn from_bytes(data: list[byte]) -> Result[Uuid, UuidError]
```

- `parse` accepts upper case, `{...}`, `urn:uuid:...`, and 32 digits without `-`. It takes
  every version, and any digits, because databases have such ones.
- `version` gives 1 to 8, or 0 when the text follows no version, as with `NIL`.
- `to_bytes` gives the 16 bytes in the order of the text. `from_bytes` reads them, and
  another number of bytes is an error.

```text
const NIL: Uuid
const MAX: Uuid
```

`NIL` has only zeros, and `MAX` only `f`. They stand for "none" and for "after all others".

`UuidError` is a record with a `message: string`. A position in it counts bytes from 0.

```text
parse: expected a digit at position 35
```

## Rules

- Every function except `v4` and `v7` is [`pure`](../../04-expert/12-pure-functions.md), and
  works in [`comptime`](../../04-expert/18-comptime.md).
- Versions 1, 2, 6, and 8 can be read, but not made. Version 7 does the work of 1 and 6
  without the address of the network card.

[Standard library](../README.md)

Designed in: [SEP-074: UUIDs](../../../proposals/074-uuids.md).
