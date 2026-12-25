# `std.files.digest`: Digests and Passwords

**Status: implemented.**

A digest is a short value for data of any size. The same data has the same digest, and a small
change gives another one.

```sigil
import std.files.digest as digest
import std.formats.encoding as encoding

fn main() -> None:
    print(encoding.hex(digest.sha256('hello')))

    let stored = digest.hash_password('correct horse')
    print(digest.check_password('correct horse', stored))      # true
```

Run [`36-digests.sl`](../../../examples/02-intermediate/36-digests.sl) for a complete program.

## Which one

| You want to | Use |
|---|---|
| know whether a file or a message changed | `sha256` |
| know that a message is from somebody with the key | `hmac_sha256`, and `same` to compare |
| store a password | `hash_password` and `check_password`, never `sha256` |
| find an error of a cable or a disk | `crc32` |
| speak an old protocol that asks for it | `old_sha1`, `old_md5` |

`data` is always a `string`, taken as UTF-8, or a `list[byte]`.

## Digests

```text
fn sha256(data: Union[string, list[byte]]) -> list[byte]
fn sha512(data: Union[string, list[byte]]) -> list[byte]
fn sha256_file(path: string) -> Result[list[byte], IoError]
fn sha512_file(path: string) -> Result[list[byte], IoError]
fn crc32(data: Union[string, list[byte]]) -> int64
fn old_sha1(data: Union[string, list[byte]]) -> list[byte]
fn old_md5(data: Union[string, list[byte]]) -> list[byte]
```

[`encoding.hex`](../formats/encoding.md) writes the bytes as other programs show them. The functions for files
read piece by piece, so a large file needs little memory.

`sha256` says that nothing changed by accident. Somebody who can change the data can also
write a new digest. The names `old_` say that it is even possible to make two texts with one digest.

All but those for files are [`pure`](../../04-expert/12-pure-functions.md), and work in
[`comptime`](../../04-expert/18-comptime.md).

### In pieces

`Sha256` and `Sha512` take data that arrives in pieces:

```sigil
let sum = digest.Sha256()
sum.add(first)
sum.add(second)
print(encoding.hex(sum.finish()))
```

```text
fn add(data: Union[string, list[byte]]) -> None
fn finish() -> list[byte]
```

After `finish`, another `add` or `finish` ends the program.

## A message with a key

```text
fn hmac_sha256(key: Union[string, list[byte]], data: Union[string, list[byte]]) -> list[byte]
fn same(a: Union[string, list[byte]], b: Union[string, list[byte]]) -> bool
```

The sender adds `hmac_sha256(key, message)` to the message. The receiver, who has the same key,
makes it again and compares.

**Compare with `same`, not with `==`.** `==` ends at the first difference, so its time tells an
attacker how much of a guess was right. `same` takes equally long wherever the two differ. Use it
for every secret, also for tokens in text. Only a different length is found at once.

## Passwords

```text
fn hash_password(text: string) -> string
fn check_password(text: string, stored: string) -> bool
```

Store the text that `hash_password` gives, and never the password. It has random bytes inside, so
two people with the same password have different texts:

```text
$scrypt$ln=16,r=8,p=2$l7qoHdx+XlN3kdeA8wKXwg$dEA4sP5XV2JBLXnAhg/pP5i8cJF4mIRuVOt7h5g3SIU
```

- **Both functions are slow on purpose**, about a quarter of a second with 64 MB of memory. Somebody
  who steals the database can then try only few passwords in a second.
- In an `async` function they are an error, because all other Tasks would wait. Call them in a
  [worker](../concurrent/worker.md).
- The settings are in the text, so a later version of Sigil can take more time for new passwords,
  and the old texts still work.
- `check_password` gives `false` for a text that is not in this form.

A program with passwords needs OpenSSL 3; see [Install](../../getting-started.md#install). The other
functions of this module do not.

[Standard library](../README.md)

Designed in: [SEP-084: Digests and Passwords](../../../proposals/084-digests-and-passwords.md).
