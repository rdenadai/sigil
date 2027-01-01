---
sep: 084
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [security]
depends-on: [042]
related: [070, 094]
---

# Digests and Passwords

> **Status:** implemented. Answers #213.

**Guide:** [`std.files.digest`](../lang/std/files/digest.md). **Example:** [`36-digests.sl`](../examples/02-intermediate/36-digests.sl).

## Motivation

A program that downloads a file wants to check it, a web service signs what it sends, and every
login needs a stored password that nobody can read. Each has one right tool, and it is easy to
take the wrong one.

## Proposal

```sigil
import std.files.digest as digest
import std.formats.encoding as encoding

fn main() -> Result[None, Error]:
    print(encoding.hex(digest.sha256('hello')))
    print(encoding.hex(try digest.sha256_file('image.iso')))

    let mark = digest.hmac_sha256('the key', 'the message')
    print(digest.same(mark, received))

    let stored = digest.hash_password('correct horse')
    print(digest.check_password('correct horse', stored))      # true
    return Ok(None)
```

| For | Function | Result |
|---|---|---|
| a file or a message that nobody changed | `sha256(data)`, `sha512(data)` | `list[byte]` |
| the same for a large file | `sha256_file(path)`, `sha512_file(path)` | `Result[list[byte], IoError]` |
| a message from somebody who knows the key | `hmac_sha256(key, data)` | `list[byte]` |
| to compare two of these | `same(a, b)` | `bool`; takes the same time wherever they differ |
| a password | `hash_password(text)` | a `string` to store |
| | `check_password(text, stored)` | `bool` |
| an error of a cable or a disk | `crc32(data)` | `int64` |
| old formats only | `old_sha1(data)`, `old_md5(data)` | `list[byte]` |

`data` is a `string`, taken as UTF-8, or a `list[byte]`.

Data in pieces, as in [SEP-076](076-gzip.md):

```sigil
let sum = digest.Sha256()
sum.add(first)
sum.add(second)
print(encoding.hex(sum.finish()))
```

`digest.Sha512()` is the same for SHA-512.

### Rules

- **SHA-256 is no way to store a password.** A computer tries billions of them in a second.
  `hash_password` is slow on purpose, and gives another text each time, because it mixes in random
  bytes.
- The text of `hash_password` holds its own settings, so later versions of Sigil can make it
  slower, and the old ones still work.
- `sha256` alone says that data did not change by accident. It does not say who made it; that is
  `hmac_sha256`.
- The names `old_` say that both can be forged. They are for protocols that ask for them.
- After `finish`, `add` and another `finish` end the program.
- `check_password` gives `false` for a text that is not from `hash_password`, and for one that asks
  for more than 1 GB.

`hash_password` takes about 250 ms and 64 MB, the least that OWASP recommends for scrypt. In async code, call it in a worker
([SEP-070](070-worker-pools.md)); it has the effect `Blocking`, so that the compiler reminds you.

## Implementation notes

- SHA-1, SHA-2, MD5, HMAC, and CRC in C in the runtime, with the published test values and Python
  as the other side.
- The text of a password has the PHC form, `$scrypt$ln=16,r=8,p=2$salt$key`, as passlib and others
  write it.
- The code of the digests is optimized in every build. Without that, 100 MB take 10 s and not 1 s.
- Passwords use scrypt from OpenSSL, linked only into programs that use it, as for
  [TLS](072-tls.md).

## Alternatives considered

- **`digest.new('md5')`**, with the name as a text. A mistake would show only when the line runs,
  and nothing would warn about the old ones.
- **A text in hexadecimal as the result.** Bytes are what other functions need, and `encoding.hex`
  is short.

## Decisions

| Question | Decision |
|---|---|
| Passwords here, although the issue does not name them? | yes: without it, people use `sha256` |

## Not included

- Encryption, and signatures with a public key. A SEP of its own, with OpenSSL.

## Revision history

### Update — 2026-12-28

- Added links to worker pools and native dependency handling for readers reviewing
  provider integration.
