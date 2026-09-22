# SEP 005 Unicode Strings Design

## Scope

Implement SEP 005 on top of the merged iterator contract from SEP 028.
Strings are immutable Unicode scalar-value sequences encoded as UTF-8. Their
runtime representation carries byte length and scalar length, so embedded NUL
values are valid data.

## Semantics

- `char` represents one Unicode scalar value, not a grapheme cluster.
- `\\u{HEX}` accepts one non-surrogate scalar value; invalid escapes fail during
  lexing or semantic validation.
- `c'...'` produces exactly one `char`.
- `len(string)` returns scalar count.
- `iter(string)` yields `Iterator[char]` through SEP 028.
- Direct string loops yield `char`; indexed loops use an `int64` scalar ordinal.
- Input replaces malformed UTF-8 subsequences with `U+FFFD`.
- Printing writes exact UTF-8 bytes and preserves embedded NUL values.
- Equality and hashing use the exact scalar sequence without normalization.

## Conversion and interpolation

`string(value)` and string interpolation use the same conversion matrix:

- `string` and `char` are accepted directly.
- `byte`, integer, floating-point, boolean, and complex values use primitive
  formatting.
- Classes and protocol values require structural `Stringable` conformance:

  ```sigil
  protocol Stringable:
      fn to_string(self) -> string
  ```

- Records, collections, `Option`, `Result`, functions, `None`, and `Object` are
  rejected unless a future proposal defines explicit formatting.

Records do not conform to `Stringable` because SEP 017 permits record
conformance only for protocols without methods.

## Runtime architecture

The existing string runtime evolves to a managed `sigil_string` handle. One
UTF-8 decoder is shared by scalar length, indexing, direct loops, iterator
pulls, input normalization, printing, equality, and hashing. No C-string
operation defines language behavior.

Templates concatenate literal and converted string pieces through a runtime
helper. Class conversions use existing protocol witness dispatch rather than a
new dynamic `Object` representation.

## Verification

Coverage must include one- through four-byte UTF-8 scalars, NUL values, invalid
escapes and surrogates, scalar length, malformed input replacement, direct and
iterator-based loops, primitive conversions, `Stringable` classes, rejected
record interpolation, templates, equality, and hashing.
