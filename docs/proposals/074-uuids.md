---
sep: 074
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [serialization]
depends-on: [042]
related: [048, 060]
---

# UUIDs

> **Status:** implemented. Answers #212.

**Guide:** [`std.formats.uuid`](../lang/std/formats/uuid.md). **Example:** [`32-uuids.sl`](../examples/02-intermediate/32-uuids.sl).

## Motivation

Databases and services name their rows and requests with UUIDs. A program can only treat one as a
text that may be anything, and cannot make one.

## Proposal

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
    print(uuid.v5(uuid.URL, 'https://example.com'))     # the same for everyone, always
    return Ok(None)
```

**A `Uuid` is a `string` that is known to be right**: 36 characters, in lower case.

```text
type Uuid = string where is_uuid(value)
```

So it prints, compares, and sorts as a text, is a key of a map, goes to another worker, and into
JSON, CSV, and a database, without a rule of its own. A wrong literal is an error when the program
is compiled, and so is a plain `string` where a `Uuid` is needed until it went through `parse`
([SEP-048](048-refinement-types.md)).

| Function | Result |
|---|---|
| `v4()` | a random one |
| `v7()` | a random one that begins with the time, so newer ones sort later. The choice for rows of a database |
| `v5(namespace, name)` | made from a name: the same name always gives the same one |
| `v3(namespace, name)` | the same with MD5, for systems that already use it |
| `parse(text)` | `Result[Uuid, UuidError]`; upper case, `{...}`, `urn:uuid:...`, and 32 digits without `-` are fine |
| `version(id)` | an `int32`: 1 to 8, or 0 when the text follows no version, as with `NIL` |
| `to_bytes(id)`, `from_bytes(data)` | the 16 bytes, in the order of RFC 9562; `from_bytes` gives a `Result` |

The constants are `DNS`, `URL`, `OID`, and `X500` for `v5` and `v3`, and `NIL` and `MAX`.

### Rules

- `v4` and `v7` take their random bits from the system, as `random.secure_bytes`. If the system
  has none, the program ends: no program can go on well without names.
- The ones that one thread makes with `v7` always grow, also in the same millisecond and when the
  clock goes back. Between threads and computers, the order is that of their clocks.
- **`v7` shows when it was made.** Use `v4` when nobody should know.
- **A UUID is not a password.** It names something, and does not prove that somebody may see it.
- `parse` accepts every version, also those that this module does not make. It accepts any 32
  digits, because databases have such ones.

## Implementation notes

- In Sigil, with the clock of `std.chrono.time`, and a private native that asks the system for 64 random
  bits, as `random.secure_bytes` does, and ends the program without them. SHA-1 and MD5 stay
  private to the module: they are not for new uses.
- `v7` fills the 74 bits after the time at random. In the same millisecond, or when the clock goes
  back, it keeps the last time and adds a random step to these bits (RFC 9562, section 6.2,
  method 2). The last one is a variable of the module, which each worker has for itself.
- It is the first standard module with a refinement type. The compiler trusts the literals of the
  standard library, which the tests check, so that a program does not pay for them.
- Tests: the examples of RFC 9562, one million of `v7` in order, a clock that goes back, all forms
  of `parse`, and Python's `uuid` as the other side.

## Alternatives considered

- **A class `Uuid`** with 16 bytes. Half of the memory, but it could not be in a record, go to a
  worker, or into JSON without exceptions in the compiler.
- **`Result` for `v4()` and `v7()`.** A `try` in front of each, for something that does not
  happen.

## Decisions

| Question | Decision |
|---|---|
| A checked `string`, or a type of its own? | the string: nothing to learn, and it works everywhere |
| Without random bits, end the program or give an error? | end it |

## Not included

- Making versions 1, 2, 6, and 8. The first ones show the address of the network card, and 7 does
  their work.

## Revision history

### Update — 2026-12-28

- Indexed UUID handling under serialization and linked refinement types and time and
  random sources.
