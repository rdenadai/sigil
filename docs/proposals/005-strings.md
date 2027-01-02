---
sep: 005
status: implemented
proposed: 2026-09-11
approved: 2026-09-21
implemented: 2026-09-22
superseded-by:
categories: [fundamentals, text]
depends-on: [003]
related: [071]
---
# Strings and Bytes

> **Status:** implemented. The compiler and runtime preserve UTF-8 byte length,
> scalar length, embedded NUL values, `char` iteration, and `char` to
> `int32`, `int64`, and checked `byte` casts.

**Guide:** [Strings and Interpolation](../lang/01-basics/04-strings.md). **Example:** [`05-strings-and-interpolation.sl`](../examples/01-basics/05-strings-and-interpolation.sl), [`05b-string-methods.sl`](../examples/01-basics/05b-string-methods.sl).

Sigil separates text from numeric bytes. A `string` is immutable Unicode text;
`byte` is an unsigned numeric value from `0` to `255`. UTF-8 is the external
and internal encoding for strings, but UTF-8 byte sequences are not exposed as
the public unit of string iteration.

## Text Model

Strings contain valid Unicode scalar values encoded as UTF-8. A scalar value is
any Unicode code point except the surrogate range `U+D800..U+DFFF`. Strings
may contain `U+0000` and are not C strings: their storage has an explicit byte
length and must not use the first NUL as an end marker.

Strings are immutable values. Operations that appear to change a string create
a new string and leave every existing value unchanged. Aliases therefore share
the same immutable text without iterator invalidation or mutation-version
checks.

The language compares strings by their exact sequence of Unicode scalar values.
Equality does not normalize, case-fold, or apply locale rules. Two canonically
equivalent sequences may compare unequal until an explicit normalization API is
defined. Normalization, locale-sensitive comparison, collation, and grapheme
cluster segmentation are outside this SEP.

Strings also have an order. `<`, `<=`, `>`, `>=`, `min`, `max`, and `list.sort`
compare the first scalar values that differ, by number, and a string comes after
each of its proper prefixes. It is the byte order of UTF-8, so a comparison is
one `memcmp`. The order is the same on every machine and in every locale, and it
agrees with equality: exactly one of `a < b`, `a == b`, and `a > b` is true. A
`char` and a `string` do not compare with each other.

The compiler and runtime must preserve both the UTF-8 byte length and the
Unicode scalar-value length. Byte length is used for storage, copying, and
interoperability; scalar-value length is used by `len` and code-point indexing.
Neither length promises constant-time computation for a general string.

## Literals and Escapes

```sigil
let name: string = 'Ana'
let greeting: string = `{name}, welcome`
let newline: string = '\n'
let nul: string = '\u{0000}'
let smile: string = '\u{1F600}'
let mark: char = c'\u{00E9}'
let line_feed: byte = b'\x0a'
```

Single-quoted literals represent strings. Backtick templates interpolate
expressions and produce strings. Byte literals use the `b` prefix and produce
one numeric `byte`. The `c` prefix produces one `char`.

**Effect typing ([SEP-022](022-effects.md)):** interpolating
a concrete class value calls its `to_string()` and propagates the method's
effective effects. In async code, a `to_string()` with inferred `Blocking` is
rejected; user effects require a compatible handler or function effect clause.
Every value with a text can be interpolated, with the text of `print`
([SEP-058](058-core-protocols.md#what-each-type-has)); a class without
`to_string()` shows its name. A `to_string()` that performs an effect or blocks
needs a variable or a field as the value, not a part of another value.
This concrete call need not satisfy the pure `Stringable` protocol, whose
method witnesses cannot add effects (SEP-017).

In a template, `\{` and `\}` are the braces themselves. `\\` is a backslash and
does not escape what follows it, so `\\{name}` is a backslash and the value.
The other escapes below work in a template too, and the brace of `\u{HEX}` opens
no interpolation. A template and a `char` literal also take `\"`.

Supported string and character escapes are:

| Escape | Meaning |
|---|---|
| `\\` | Backslash |
| `\'` | Single quote |
| `\n` | Line feed (`U+000A`) |
| `\r` | Carriage return (`U+000D`) |
| `\t` | Horizontal tab (`U+0009`) |
| `\0` | NUL (`U+0000`) |
| `\u{HEX}` | One Unicode scalar value, one to six hexadecimal digits |

`\u{HEX}` must be in `U+0000..U+10FFFF` and must not name a surrogate. A
`char` literal must decode to exactly one scalar value. An empty literal,
multiple scalar values, an invalid escape, or an invalid scalar value is a
compile-time error. `\xNN` is a byte-literal escape and is not a way to insert
arbitrary invalid UTF-8 into a string.

`r'...'` and `r"..."` are strings without escapes: each `\` is a plain character, as a pattern of
[`std.formats.regex`](073-regular-expressions.md) needs it. Such a literal ends at the next quote of its
kind, so a `'` can only be in the form with `"`.

The lexer may preserve source spelling in the AST, but semantic analysis must
decode and validate escapes before code generation. Source files are UTF-8;
the CLI reports an input-encoding diagnostic instead of compiling an invalid
source file.

## Characters

`char` is the public unit for one Unicode scalar value. It is not a grapheme
cluster and does not necessarily correspond to one user-perceived character.
For example, a base letter followed by a combining mark contains two `char`
values, while a flag emoji may contain multiple scalar values.

`char` supports equality, ordering by scalar value, hashing, printing, and
conversion to a one-scalar `string`. Converting a `string` to `char` succeeds
only when the string contains exactly one scalar value. `int32(c)` and
`int64(c)` give the scalar value. Converting `char` to `byte` is not implicit;
`byte(c)` traps at runtime when the scalar value does not fit in `0..255`.
UTF-8 encoding requires an explicit string conversion. Other numeric casts
from `char`, and casts from a number to `char`, are not defined.

## Length and Indexing

`len(string)` returns the number of Unicode scalar values, not the number of
UTF-8 bytes. Positions, such as the result of `find`, are zero-based
scalar-value indexes.

`text[index]` is not supported (`E0381`). If a later operation adds it, it uses
the same index, returns a `char`, is not promised to be O(1), and rejects an
index out of range with the normal bounds failure. It must never split a scalar
value.

## Operations

A string has these methods. None of them changes the receiver.

| Method | Return | Notes |
|---|---|---|
| `contains(text)` | `bool` | reports whether `text` occurs in the string |
| `starts_with(text)` | `bool` | reports whether the string begins with `text` |
| `ends_with(text)` | `bool` | reports whether the string ends with `text` |
| `find(text)` | `Option[int64]` | returns the scalar-value index of the first occurrence, or `None` |
| `split(separator)` | `list[string]` | returns the parts between the separators |
| `replace(old, new)` | `string` | replaces every occurrence of `old` with `new` |
| `trim()` | `string` | removes the white space at both ends |
| `join(parts)` | `string` | joins a `list[string]`, with the receiver between the parts |
| `len()` | `int64` | returns the number of scalar values, the same as `len(text)` |

[SEP-071](071-text-operations.md) adds methods for case, parts, lines, and padding, and the ones of `char`.

The methods compare exact scalar-value sequences, so they follow the same rule
as string equality. Occurrences are found from left to right and do not overlap.
Embedded NUL values are data.

`contains`, `starts_with`, and `ends_with` return `true` for an empty `text`, and
`find` returns `0`. `split` and `replace` trap when the separator or `old` is
empty, because an empty string occurs everywhere.

`split` keeps empty parts: `',a,'` split at `','` gives `''`, `'a'`, and `''`, and
an empty string gives one empty part. For a non-empty separator,
`separator.join(text.split(separator))` returns the original text. `join` of an
empty list returns an empty string.

`trim` removes the scalar values that have the Unicode `White_Space` property.
That includes the line endings and `U+00A0`, but not `U+200B` or `U+FEFF`.

See [`05b-string-methods.sl`](../examples/01-basics/05b-string-methods.sl).

## Iteration

Strings are immutable iterator sources:

```sigil
for value in text:
    print(value)          # value: char

for index, value in text:
    print(index)           # index: int64, ordinal scalar-value index
    print(value)           # value: char
```

The iterator contract is defined by [Iterator Values and
Consumption](028-iterator-values-and-consumption.md):
`iter(text)` creates `Iterator[char]`, and `next(iterator)` returns one `char`
per successful pull. The iterator decodes one complete UTF-8 scalar value at
a time and never exposes continuation bytes. `skip`, `take`, `transform`,
`filter`, `to_list`, `reduce`, and `each` therefore operate on `char` when
their source is a string.

Strings need no mutation-version check. Every iterator over the same string
starts at its own beginning unless an existing iterator is passed through an
adapter; aliases of that iterator share its cursor as specified by SEP 028.

## Input, Output, and Interoperability

`input()` reads a byte stream and returns valid Unicode text. Valid UTF-8 is
preserved. Each malformed UTF-8 subsequence is replaced with `U+FFFD`; input
never returns an invalid string. Line-ending removal applies to the input line
terminator and does not remove embedded NUL values.

`print(string)` writes exactly the string's UTF-8 bytes followed by a newline.
`print(char)` writes the scalar value's UTF-8 encoding followed by a newline.
Embedded NUL values are printed as data, not treated as terminators.

The runtime may create a temporary NUL-terminated buffer when calling an
external C API that requires one. Such a buffer is an interoperability detail;
it is not the representation or length contract of `string`.

## Ownership and Runtime Representation

String literals may use immutable static storage. Input, interpolation,
string methods, casts, and other dynamic operations create managed immutable
string values. Records, collections, tuples, `Option`, `Result`, function
arguments, locals, and returns retain and release managed strings according to
the normal ownership rules.

The compiler-owned representation must contain at least:

- a pointer or equivalent reference to UTF-8 bytes;
- the exact UTF-8 byte length;
- the scalar-value length, or enough metadata to compute it safely;
- ownership state that distinguishes static literals from releasable values.

Runtime helpers must not inspect Sigil closure, record, or generic layouts.
They receive explicit string handles and lengths through compiler-defined ABI
functions.

## Future Unicode Work

This SEP intentionally does not define:

- grapheme-cluster iteration or user-perceived character APIs;
- Unicode normalization or locale-sensitive comparison;
- collation, or case and formats that depend on a locale;
- regular-expression Unicode semantics;
- mutable strings or in-place editing;
- arbitrary byte strings. Use collections of `byte` for binary data.

Those features require separate contracts and must not change the meaning of
`char`, `len(string)`, or existing string iteration retroactively.

## See Also

- [Primitive Types](003-primitive-types.md) for the type vocabulary.
- [Variables](002-variables.md) for bindings that store strings.
- [Control Flow](006-control-flow.md) for direct string loops.
- [Built-in Functions](008-builtins.md) for `len`, `input`, and `print`.
- [Iterator Values and Consumption](028-iterator-values-and-consumption.md).
- [Lazy Pipeline Operations](029-lazy-pipeline-operations.md).

## Revision history

### Update — 2026-12-28

- Linked the string representation to primitive types and the text operations that
  consume strings.

### Update — 2027-01-01

- `\u{HEX}` works in a backtick template (#883). `check` now reports an
  unsupported escape, with its place, in templates, `char` literals and the
  messages of contracts and assertions, which failed in code generation or kept
  the text as written. The native compiler no longer lets `check` pass `c'\a'`,
  `c'\u0041'`, `c'\101'` and the other escapes outside the table, which it could
  not compile. The Python reference does not read `\u{HEX}` in a template.
