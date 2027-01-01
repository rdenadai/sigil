---
sep: 085
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [serialization]
depends-on: [009, 018]
related: [056, 062]
---

# Binary Data

> **Status:** implemented. Answers #342.

**Guide:** [`std.formats.binary`](../lang/std/formats/binary.md). **Example:** [`34-binary-data.sl`](../examples/02-intermediate/34-binary-data.sl).

## Motivation

Images, network protocols, and files of old programs put numbers into bytes: two for a version,
four for a length. To read them by hand takes shifts and additions, and each forgets the case in
which the data ends too early.

## Proposal

```sigil
import std.formats.binary as binary

fn main() -> Result[None, Error]:
    let out = binary.Writer()
    try out.uint(1, bytes=2)
    try out.uint(5, bytes=4)
    out.text('hello')
    print(out.to_bytes())

    let data = binary.Reader(out.to_bytes())
    let version = try data.uint(bytes=2)
    let length = try data.uint(bytes=4)
    print(try data.text(length))                 # hello
    print(data.left())                           # 0
    return Ok(None)
```

| `Reader(data, order=Order.Big)` | `Writer(order=Order.Big)` | |
|---|---|---|
| `uint(bytes)` | `uint(value, bytes)` | a whole number from 0 on, in 1 to 8 bytes |
| `int(bytes)` | `int(value, bytes)` | one with a sign |
| `float(bytes)` | `float(value, bytes)` | in 4 or 8 bytes |
| `bytes(count)` | `bytes(data)` | as they are |
| `text(count)` | `text(value)` | UTF-8; `count` is in bytes |
| `skip(count)`, `left()`, `position()` | `to_bytes()`, `len()` | |

- Numbers are an `int64` or a `float64`, whatever they take in the data. Sigil needs no new types
  for that.
- The enum `Order` has `Big`, as networks write, and `Little`, as most computers do. A method takes
  `order=` too, for data that mixes both.
- **Everything that reads gives a `Result`.** `BinaryError` has a `message` and the `position`: where
  the value starts, or the first wrong byte of a text. Its `reason`, a `BinaryReason`, is `TooShort`,
  `DoesNotFit` for 8 bytes over the largest `int64`, or `NotText`. After an error, the reader is
  where it was.
- A size and a count can come from the data, too. So a size outside of its range, such as
  `uint(bytes=9)`, and a negative count are `DoesNotFit`, and never end the program.
- `uint` and `int` of a `Writer` give a `Result` too: 70,000 does not fit in 2 bytes. The others
  always work. A `float` too large for 4 bytes becomes infinity, and a size other than 4 and 8 for it
  is a broken contract of the program.
- A `count` that comes from the data reserves no memory before the bytes are there. So a wrong
  length cannot use up the memory.

### Files and connections

`Reader` and `Writer` work on memory. For a file, read a part, and look into it:

```sigil
let head = binary.Reader(try file.read_exact(16))
let body = try file.read_exact(try head.uint(bytes=4))
```

`read_exact(count)` is new for `File`, and `net.read_exact(stream, count)` for a connection. Both
give all the bytes, or an error when there are fewer: `InvalidData` for a file, which is then at its
end, and `Closed` for a connection. A `Buffer` of `std.files.io` has `read_exact` too, so that it can take
the place of a file.

## Implementation notes

- In Sigil. Private natives give the bits of a float, and copy a part of a list. Tests: each size and order against Python's `struct`, the largest and smallest
  numbers, data cut at each byte, random writes that are read back.

## Alternatives considered

- **`read_u16`, `read_i32`, and so on.** Twenty names, for types that Sigil does not have.
- **A pattern**, `binary.unpack('>HI', data)`. A language in a text, and the types of the results
  are unknown.
- **`Reader` over a file.** Every step could wait, so async code would need a second version.

## Decisions

| Question | Decision |
|---|---|
| `Order.Big` when nothing is said? | yes: formats that others made mostly use it |
| A size or a count that is wrong? | an error with a reason, because it can come from the data |
| Does `to_bytes` give the list of the writer? | no, a copy: a later write must not change it |

## Not included

- Single bits, and records that are read as a whole.

## Revision history

### Update — 2026-12-28

- Linked binary data operations to collections, Result propagation, file buffers and
  encodings.
