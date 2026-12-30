# `std.formats.encoding`: Hex, Base64, and UTF-8

**Status: implemented.**

`std.formats.encoding` turns bytes into text and back. A log, a header, or a JSON document holds
text only, so a key or a checksum goes there as hex or base64.

```sigil
import std.formats.encoding as encoding

fn main() -> Result[None, Error]:
    print(encoding.hex(encoding.utf8('olá')))        # 6f6cc3a1
    print(encoding.base64(encoding.utf8('olá')))     # b2zDoQ==
    let data = try encoding.from_base64('b2zDoQ==')
    print(try encoding.from_utf8(data))              # olá
    return Ok(None)
```

A function with the name of an encoding writes it, and the one with `from_` reads it.

Run [`27-encodings.sl`](../../../examples/02-intermediate/27-encodings.sl) for a complete
program.

## Hex and base64

```text
fn hex(data: list[byte]) -> string
fn from_hex(text: string) -> Result[list[byte], EncodingError]
fn base64(data: list[byte]) -> string
fn from_base64(text: string) -> Result[list[byte], EncodingError]
fn base64_url(data: list[byte]) -> string
fn from_base64_url(text: string) -> Result[list[byte], EncodingError]
```

| Function | Writes |
|---|---|
| `hex` | two digits for each byte, in lower case |
| `base64` | four characters for three bytes, with `=` at the end when the bytes do not fill them |
| `base64_url` | the same with `-` and `_` in the place of `+` and `/`, and without `=`: for links and file names |

Reading is strict, so a damaged text is an error and not other bytes:

| Function | Accepts | An error |
|---|---|---|
| `from_hex` | digits in both cases | an odd number of digits, `0x`, spaces, `:` |
| `from_base64` | what `base64` writes | a missing `=`, spaces, new lines, `-` and `_` |
| `from_base64_url` | what `base64_url` writes, also with its `=` | `+` and `/`, and the rest as above |

A last digit with bits that belong to no byte, as in `b2zDoR==`, is an error too: two
texts would otherwise mean the same bytes.

Base64 in a mail or in a PEM file has line breaks. Take them out first:

```sigil
let data = try encoding.from_base64(text.replace('\n', ''))
```

## Text and bytes

```text
fn utf8(text: string) -> list[byte]
fn utf8_len(text: string) -> int64
fn from_utf8(data: list[byte]) -> Result[string, EncodingError]
fn from_utf8_lossy(data: list[byte]) -> string
```

- `utf8` gives the bytes of a text, which every string has as UTF-8.
- `utf8_len` gives how many bytes `utf8` would give, without making the list.
- `from_utf8` gives the text, or an error when a byte is wrong or a character is cut.
- `from_utf8_lossy` always gives a text. It puts `U+FFFD` in the place of each byte that
  is not part of a character. Use it to show the output of another program, and not for
  data that you write back.

Bytes that arrive in pieces, as from [`std.network.net`](../network/net.md), can end in the middle of a
character. Collect them, and decode the whole.

[`fs.read_text`](../files/fs.md#whole-files) reads a file as strict UTF-8, so it needs none of
these functions.

## `EncodingError`

A record with a `message: string` and a `position: int64`. The position counts from 0:
characters for a text, and bytes for `from_utf8`. For a text that is too short, it is the
length.

```text
from_hex: expected a digit at position 3 but got 'g'
```

`main` can return it as an `Error`, as in the first example.

## Rules

- Every function is [`pure`](../../04-expert/12-pure-functions.md), and works in
  [`comptime`](../../04-expert/18-comptime.md).
- Hex and base64 hide nothing: everybody can read them back. They are no encryption.
- The time depends on the data. Do not compare secrets as text: use
  [`digest.same`](../files/digest.md).

[Standard library](../README.md)

Designed in: [SEP-062: Binary and Text Encodings](../../../proposals/062-binary-and-text-encodings.md).
