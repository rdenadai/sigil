---
sep: 062
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-24
superseded-by:
categories: [serialization, text]
depends-on: [005, 061]
related: [085]
---

# Binary and Text Encodings

> **Status:** implemented. Answers #203, without percent encoding, which goes with URLs
> (#341).

**Guide:** [`std.formats.encoding`](../lang/std/formats/encoding.md). **Example:** [`27-encodings.sl`](../examples/02-intermediate/27-encodings.sl).

## Motivation

A program has bytes, such as a key or a checksum, and no way to write them
into a log, a header, or a JSON document. The other direction is missing too. For text,
`io.decode_utf8` replaces what is not UTF-8, so a program cannot find out that its input
is damaged.

## Proposal

One module, `std.formats.encoding`, with a pair of functions for each encoding: `x` writes, and
`from_x` reads.

```sigil
import std.formats.encoding as encoding

fn main() -> Result[None, Error]:
    print(encoding.hex(encoding.utf8('olá')))        # 6f6cc3a1
    print(encoding.base64(encoding.utf8('olá')))     # b2zDoQ==
    let data = try encoding.from_base64('b2zDoQ==')
    print(try encoding.from_utf8(data))              # olá
    return Ok(None)
```

`Error` is the protocol of [SEP-058](058-core-protocols.md): `main` can return any error that
has a `message`.

| Function | Result |
|---|---|
| `hex(data: list[byte])` | `string`, in lower case |
| `from_hex(text: string)` | `Result[list[byte], EncodingError]` |
| `base64(data)` | `string`, the standard alphabet with `=` at the end |
| `from_base64(text)` | `Result[list[byte], EncodingError]` |
| `base64_url(data)` | `string`, with `-` and `_`, without `=` |
| `from_base64_url(text)` | `Result[list[byte], EncodingError]` |
| `utf8(text: string)` | `list[byte]` |
| `from_utf8(data: list[byte])` | `Result[string, EncodingError]` |
| `from_utf8_lossy(data)` | `string`, with U+FFFD in the place of what is not UTF-8 |

`base64` and `base64_url` are two functions and not one with an option: the call then
says which text it makes, and code that reads one never accepts the other by accident.

### What is accepted

Reading is strict. A text either is what the writer makes, or is an error:

| Encoding | Accepted | An error |
|---|---|---|
| hex | both cases, also mixed | an odd number of digits, `0x`, spaces, `:` |
| base64 | the standard alphabet, with its `=` | a missing `=`, spaces and new lines, `-` and `_`, bits that are lost at the end (`b2zDoR==`) |
| base64 for URLs | the URL alphabet, with or without `=` | `+` and `/`, and the rest as above |
| UTF-8 | what the Unicode standard calls well formed | overlong forms, surrogates, values over U+10FFFF, a cut character |

- Lost bits are an error because two texts would otherwise mean the same bytes, which
  hides changes in a signed text (RFC 4648, section 3.5).
- Text with line breaks, as in a mail or a PEM file, needs one step more:
  `encoding.from_base64(text.replace('\n', ''))`.
- An empty text gives an empty list, and the other way.

### `EncodingError`

```sigil
export record EncodingError:
    message: string
    position: int64
```

`position` counts from 0: characters for a text, and bytes for `from_utf8`. A text that is
too short has its length there. For a sequence of UTF-8 that is wrong or cut, it is the first byte
of the sequence, and for lost bits the digit that has them. There is no `reason`, by the rule of
[SEP-061](061-errors-of-the-standard-library.md): a program does the same for every damaged
input. The message names the function and what it found:

```text
from_hex: expected a digit at position 3 but got 'g'
from_base64: expected a digit or '=' at position 3 but got the end
from_utf8: expected a character at position 1 but got the byte 0xc3
```

### UTF-8 and `std.files.io`

`io.encode_utf8` and `io.decode_utf8` move here, as `utf8` and `from_utf8_lossy`. Two
names for one thing would stay for ever, and the name `decode_utf8` does not say that it
replaces bytes. The old names are gone.

`fs.read_text` and `File.read_text` stay strict, and need none of these functions.

## Rules

- Every function is `pure`, works in `comptime`, and keeps nothing. So
  `const MARK = comptime encoding.hex(encoding.utf8('ok'))` is possible.
- The whole input is in memory. The result of `hex` has 2 characters for a byte, and the
  one of `base64` has 4 for 3 bytes.
- The time depends on the data. Do not compare secrets as text.

## Implementation notes

- `src/std/formats/encoding.sl` has the functions and the messages. UTF-8 keeps the C code that
  `string` uses, with one more native that gives the position of the first wrong byte.
- The loops of hex and base64 are in C, in `src/runtime/encoding.c`. In Sigil, with
  `--optimize` and 5 MB, they took 290 ms and 200 ms to write and about 140 ms to read, so
  17 to 38 MB in a second. The ones in C take 24 to 42 ms.
- Every program links this file, because `comptime` runs it too, and it needs nothing from
  the system.
- `from_utf8_lossy` gives one U+FFFD for each wrong byte, as `input()` does.
- Tests: the vectors of RFC 4648, section 10; every length up to 64 both ways; every
  single damaged character; the table of malformed UTF-8 of the Unicode standard; a
  property test for each pair.

## Alternatives considered

- **`std.hex` and `std.base64`**, with `encode` and `decode`, as in Python and in the text
  of #203. Clear calls, and two more modules with two functions each. UTF-8 would need a
  third.
- **Methods**, such as `data.hex()`. The built-in types would grow with every encoding,
  and a list of any other type has no such method.
- **Permissive reading**, which skips spaces and adds `=`. It hides damage, and the strict
  function with one `replace` says what is accepted.
- **An option** `base64(data, url=true)`. See above.

## Decisions

| Question | Decision |
|---|---|
| Do the two functions of `std.files.io` move, or only get a strict neighbor? | move: UTF-8 is an encoding like the others, and `std.files.io` already changes with SEP-061 |
| Does the URL form accept `=`? | yes: tokens in the wild have both, and neither is ambiguous |

## Not included

- **Percent encoding.** What must be escaped depends on the part of the URL, and a form
  writes a space as `+`. A function without that context is used wrong. #341 decides it
  with the type for a URL, which is the only thing that needs it.
- Reading and writing in pieces. No use for it until a large body is sent with base64.
- Base32, Ascii85, quoted-printable, and other character sets, such as Latin-1.
- Comparing secrets in constant time. It belongs to a module for cryptography.

## See also

- [SEP-005: Strings and Bytes](005-strings.md)
- [SEP-042: Standard Library Modules](042-standard-library-modules.md)
- [SEP-061: Errors of the Standard Library](061-errors-of-the-standard-library.md)

## Revision history

### Update — 2026-12-28

- Linked encoding operations to strings, typed errors and binary I/O.
