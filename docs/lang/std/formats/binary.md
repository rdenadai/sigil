# `std.formats.binary`: Numbers and Text in Bytes

**Status: implemented.**

Images, network protocols, and files of old programs put numbers into bytes: two for a
version, four for a length. `Reader` takes such values out of a `list[byte]`, one after the
other, and `Writer` puts them there.

```sigil
import std.formats.binary as binary

fn main() -> Result[None, Error]:
    let out = binary.Writer()
    try out.uint(1, bytes=2)
    try out.uint(5, bytes=4)
    out.text('hello')
    print(out.to_bytes())                        # [0, 1, 0, 0, 0, 5, 104, 101, 108, 108, 111]

    let data = binary.Reader(out.to_bytes())
    let version = try data.uint(bytes=2)
    let length = try data.uint(bytes=4)
    print(try data.text(length))                 # hello
    print(data.left())                           # 0
    return Ok(None)
```

Run [`34-binary-data.sl`](../../../examples/02-intermediate/34-binary-data.sl) for a complete
program.

## `Reader`

```text
Reader(data: list[byte], order: Order = Order.Big)
fn uint(bytes: int64, order: Option[Order] = None) -> Result[int64, BinaryError]
fn int(bytes: int64, order: Option[Order] = None) -> Result[int64, BinaryError]
fn float(bytes: int64, order: Option[Order] = None) -> Result[float64, BinaryError]
fn bytes(count: int64) -> Result[list[byte], BinaryError]
fn text(count: int64) -> Result[string, BinaryError]
fn skip(count: int64) -> Result[None, BinaryError]
fn left() -> int64
fn position() -> int64
```

| Method | Reads |
|---|---|
| `uint` | a whole number from 0 on, in 1 to 8 bytes |
| `int` | a whole number with a sign, in 1 to 8 bytes |
| `float` | a number in 4 or 8 bytes |
| `bytes` | the next `count` bytes, as a new list |
| `text` | UTF-8. `count` is in bytes, not in characters |
| `skip` | nothing: it goes on after `count` bytes |

`left` is how many bytes are still to read, and `position` how many are done. `loop data.left() > 0:`
reads to the end.

Data from a stranger cannot end the program: whatever a size or a count from the data says, the
answer is a value or an error. A count takes no memory before the bytes are there.

## `Writer`

```text
Writer(order: Order = Order.Big)
fn uint(value: int64, bytes: int64, order: Option[Order] = None) -> Result[None, BinaryError]
fn int(value: int64, bytes: int64, order: Option[Order] = None) -> Result[None, BinaryError]
fn float(value: float64, bytes: int64, order: Option[Order] = None) -> None
fn bytes(data: list[byte]) -> None
fn text(value: string) -> None
fn to_bytes() -> list[byte]
fn len() -> int64
```

- `uint` and `int` give an error for a value that does not fit: 70,000 needs more than 2 bytes.
- `float` with `bytes=4` keeps about 7 digits. A number that is too large for 4 bytes becomes
  infinity. A size other than 4 and 8 is an error in the program.
- `text` writes no length. Write the length of its bytes, those of
  [`encoding.utf8(value)`](encoding.md), before it.
- `to_bytes` gives a copy, so the writer can go on. `len(out)` works too.

## Which byte comes first

`Order.Big` writes the byte that counts most first, as networks do. `Order.Little` starts with the
other end, as most computers do, and formats such as WAV and ZIP. Give it once for all numbers, or
to one method, for data that mixes both:

```sigil
import std.formats.binary as binary
from std.formats.binary import Order

fn main() -> Result[None, Error]:
    let out = binary.Writer(Order.Little)
    try out.uint(1, bytes=2)
    try out.uint(1, bytes=2, order=Order.Big)
    print(out.to_bytes())                        # [1, 0, 0, 1]
    return Ok(None)
```

## Files and connections

`Reader` works on memory. For a file, read a part with
[`read_exact`](../files/io.md#file), and look into it:

```sigil
import std.formats.binary as binary
import std.files.fs as fs

fn body_of(path: string) -> Result[list[byte], Error]:
    let file = try fs.open(path)
    let head = binary.Reader(try file.read_exact(16))
    return Ok(try file.read_exact(try head.uint(bytes=4)))
```

[`net.read_exact(stream, count)`](../network/net.md#read_exact) does the same for a connection.

## Errors

`BinaryError` is a record with `reason: BinaryReason`, `message: string`, and `position: int64`.

| `BinaryReason` | When |
|---|---|
| `TooShort` | the data ends before the value does |
| `DoesNotFit` | a number is outside of what its place can hold: a value for its bytes, 8 bytes over the largest `int64`, a size other than 1 to 8, or a negative count |
| `NotText` | the bytes are not UTF-8 |

`position` counts from 0 and is where the value starts. For `NotText` it is the first wrong byte.
After an error the reader is where it was before the call, and a writer has written nothing.

[Standard library](../README.md)

Designed in: [SEP-085: Binary Data](../../../proposals/085-binary-data.md).
