# Primitive Types

> **Status:** parser-only

## Overview

Primitive annotations are recognized by the lexer and accepted by declaration,
parameter, and return-type parsing. They describe the type vocabulary only;
range checks, conversions, operations, and runtime values are semantic or
backend concerns.

## Syntax

The primitive type vocabulary is:

`byte`, `int8`, `int32`, `int64`, `float32`, `float64`, `complex`, `bool`,
`string`, `none`, `ellipsis`, `object`, and `callable`.

`int` is a lexer alias for `int32`; `float` is a lexer alias for `float32`.
Custom identifiers are accepted as object type names. Collection annotations
such as `list[int32]` are parsed separately from primitive annotations.

## Semantics

Type names are case-sensitive except for the lowercase built-in aliases. The
lexer recognizes decimal, prefixed integer, floating-point, and complex
literals; the parser stores their source spelling. A `string` literal is
single-quoted, and a byte literal uses the `b'...'` prefix.

The parser can infer a declaration annotation from a literal when no explicit
annotation is present. It also creates a default AST value for some annotated
declarations without an initializer. Type compatibility and const enforcement
belong to semantic analysis.

## Examples

```sigil
let octal: int32 = 0o17
let mask: int64 = 0xff
let ratio: float64 = 1.5e2
let imaginary: complex = 3i
let data: byte = b'X'
let label: string = 'sigil'
let callback: callable = none
```

## Edge cases

- `int` and `float` are aliases, not separate primitive types.
- Unsigned integer names are not built-in annotations.
- The current lexer recognizes complex literals with an `i` suffix; grammar
  text mentioning other suffixes is not current lexer behavior.
- `none` and `ellipsis` are literal/type spellings, not string values.
- A custom type name is accepted syntactically but is not resolved here.

## See also

- [Variables](02-variables.md) for annotation and inference positions.
- [Functions](07-functions.md) for parameter and return annotations.
- [Strings](05-strings.md) for string literal details.
