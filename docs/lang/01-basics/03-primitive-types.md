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
`string`, `None`, `Ellipsis`, `Object`, and `Callable`.

Callable signatures use parameter types followed by return type. For example,
`Callable[int32, int32, int32]` accepts two `int32` arguments and returns
`int32`.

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

`None` as a value belongs to `Option[T]`. An unannotated declaration such as
`let value = None` implicitly infers `Option[Unknown]`; an explicit
`Option[T]` annotation is preferred when the contained type is known. `None`
as a return annotation remains the empty return type.

## Examples

```sigil
let octal: int32 = 0o17
let mask: int64 = 0xff
let ratio: float64 = 1.5e2
let imaginary: complex = 3i
let data: byte = b'X'
let label: string = 'sigil'
let callback: Callable = None
```

## Edge cases

- `int` and `float` are aliases, not separate primitive types.
- The current lexer recognizes complex literals with an `i` suffix; grammar
  text mentioning other suffixes is not current lexer behavior.
- `None` and `Ellipsis` are literal/type spellings, not string values.
- A custom type name must resolve to a declared class during semantic analysis.

## See also

- [Variables](02-variables.md) for annotation and inference positions.
- [Functions](07-functions.md) for parameter and return annotations.
- [Strings](05-strings.md) for string literal details.
