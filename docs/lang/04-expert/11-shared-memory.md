# Shared Memory

**Status: implemented.** `std.system.shared` works on Linux; macOS is best effort and
Windows is future work. See [SEP-044](../../proposals/044-process.md).

Processes do not see each other's values. `std.system.shared` gives them the same
bytes: one program creates a buffer with a name, another opens it by that name,
and both read and write without a copy.

```sigil
import std.system.shared as shared
from std.system.shared import SharedError

fn main() -> Result[None, SharedError]:
    let buffer = try shared.create('counter', 16)
    shared.set_i64(buffer, 8, 42)
    print(shared.get_i64(buffer, 8))
    print(shared.atomic_add_i64(buffer, 0, 1))
    try shared.unlink('counter')
    return Ok(None)
```

Run [`21e-shared-memory.sl`](../../examples/04-expert/21e-shared-memory.sl) for
a program whose two child processes add to one total. To send small or
structured data to a child, use its [pipes](10-processes.md) instead.

## Create, open, and unlink

| Call | Use |
|---|---|
| `shared.create(name, size)` | a new buffer of `size` bytes, all 0 |
| `shared.open(name)` | the buffer that another program (or this one) created |
| `shared.unlink(name)` | remove the name; buffers already open keep working |
| `shared.allocate(size)` | a buffer without a name, for the [workers](16-workers.md) of this program |
| `shared.size(buffer)` | its size in bytes, an `int64` |

The first four return a `Result` with a `SharedError`, whose `reason` is
`InvalidArgument`, `NotFound`, `AlreadyExists`, `PermissionDenied`, or
`Other { errno }`, with the number that the system gives.

A name has 1 to 30 characters from `A-Z`, `a-z`, `0-9`, `_`, `.`, and `-`. Names
are common to every program on the machine, so put something of your own in
them, such as `process.id()`. Only programs of the same user can open a buffer,
and `open` refuses one that belongs to another user.

A buffer is closed when your program no longer refers to it. **Its name is
not removed**, not even when the program ends or fails: the memory stays in use
until somebody calls `unlink` or the machine restarts. Once every program has
opened the buffer, unlink the name at once; then nothing can stay behind.

## Read and write

Offsets are in bytes, from 0. Each number type has its own calls:

| Type | Bytes | Read | Write |
|---|---|---|---|
| `byte` | 1 | `get_u8(buffer, offset)` | `set_u8(buffer, offset, value)` |
| `int32` | 4 | `get_i32` | `set_i32` |
| `int64` | 8 | `get_i64` | `set_i64` |
| `float64` | 8 | `get_f64` | `set_f64` |
| `list[byte]` | any | `read_bytes(buffer, offset, count)` | `write_bytes(buffer, offset, data)` |

For text, use `utf8` and `from_utf8` of [`std.formats.encoding`](../std/formats/encoding.md) with
the last row. A buffer holds bytes only: lists, strings, and records of Sigil cannot live in it.

An access that does not fit in the buffer is a mistake in the program and ends
it, like an index outside a list:

```text
Runtime error: shared buffer: offset 12 out of range for a 4-byte access in a 8-byte buffer
```

## Two processes at once

The calls above give no order. While another process writes, a read may see an
old value, or a mix of two when the offset is not a multiple of the size. Use
the atomic calls for whatever two processes touch at the same time:

| Call | Use |
|---|---|
| `atomic_load_i64(buffer, offset)` | read |
| `atomic_store_i64(buffer, offset, value)` | write |
| `atomic_add_i64(buffer, offset, delta)` | add, and return the value before |
| `compare_exchange_i64(buffer, offset, expected, desired)` | write `desired` if the value is `expected`; return the value found |

The same calls exist with `_i32`. The offset must be a multiple of 4 for `_i32`
and of 8 for `_i64`.

Atomic calls also give an order to the plain ones. Write the data, then
store a flag; a process that loads the flag then sees all of the data. The page about
[memory safety](19-memory-safety.md#workers-share-only-what-you-send) has all the rules:

```sigil
shared.write_bytes(buffer, 8, data)
shared.atomic_store_i32(buffer, 0, 1)
```

```sigil
loop shared.atomic_load_i32(buffer, 0) == 0:
    await time.sleep(time.milliseconds(1))
let data = shared.read_bytes(buffer, 8, 100)
```

There is no call that waits for a change: check with `time.sleep` as above, or
send a byte through a pipe.

Every process that can open a buffer can also change it at any time, so check
what you read before you use it as a count or an offset. If another process makes
the memory itself smaller, an access to the lost part ends your program with
`Runtime error: shared buffer: its memory is gone`.

[Previous: Child processes](10-processes.md) | [Expert](README.md) | Next: [Pure functions](12-pure-functions.md)

Designed in: [SEP-044: Child Processes and Shared Buffers](../../proposals/044-process.md).
