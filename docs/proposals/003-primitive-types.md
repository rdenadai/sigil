---
sep: 003
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-23
superseded-by:
categories: [fundamentals, type-system]
depends-on: []
related: [004, 020]
---
# Primitive Types

> **Status:** implemented. Primitive types, including Unicode `char`, are
> implemented through the compiler and native runtime.

**Guide:** [Values and Primitive Types](../lang/01-basics/03-values.md). **Example:** [`03-primitive-types.sl`](../examples/01-basics/03-primitive-types.sl).

## Overview

Primitive annotations are recognized by the lexer and accepted by declaration,
parameter, and return-type parsing. They describe the type vocabulary only;
range checks, conversions, operations, and runtime values are semantic or
backend concerns.

## Syntax

The primitive type vocabulary is:

`byte`, `char`, `int8`, `int32`, `int64`, `float32`, `float64`, `complex`,
`bool`, `string`, `None`, `Ellipsis`, `Object`, and `Callable`. Bare `Callable` is
recognized by the parser but rejected by semantic analysis wherever a type is written,
also inside of another type, because it has no lowerable function signature.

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
single-quoted, and a byte literal uses the `b'...'` prefix. A byte literal
must decode to exactly one byte and has an unsigned value from `0` to `255`.

An integer literal, including its sign, is an `int32` when the value fits and
an `int64` otherwise. A value outside `int64` is an error. Where a wider or
narrower numeric type is declared, the literal takes that type directly, and so
does a constant expression that fits; [SEP-004](004-operators.md) has the rules for
bit and shift operators between literals. A type is declared by a binding, a
parameter, a returned value, a default, a field, or a collection element. This
also holds beside other values, as in `let sizes: list[int8] = [size(), 9]`, and
in the branches of `? :` and `match`. A `byte` takes a byte
literal, or an integer literal or constant expression from `0` to `255`; a value outside is
`E0380`, and any other integer needs `byte(x)`. A variable keeps its own type: assigning
an `int64` variable to an `int32` binding is an error, even when its current
value would fit.

A floating-point literal takes the floating type its use expects, by the same
rule: a declared type, or the target of a `float64(...)` or `complex(...)`
cast. A complex value expects `float64` components. The literal keeps that
precision behind a sign, in arithmetic made only of literals, in the branches of
a ternary, and next to an operand of the wider type (`x * 2.5`, `[x, 2.5]`,
`2.5 in xs`). In a union it takes the member type that would store it. A
quotient of integer literals is a floating value, so `float64(1 / 3)` is the
`float64` nearest to one third. Integer arithmetic of literals beyond `int32` is
computed exactly while its values fit `int64` and converted after, so
`float64(9007199254740993 % 10)` is `3`. Everywhere else the literal is a `float32`.
A literal that its type rounds to infinity is an error (`E0380`) at the literal,
so `print(1e300)` needs `float64(1e300)`; every finite value of the type is
accepted. Constant arithmetic follows IEEE 754 instead: `3e38 * 10.0` is `inf`.

Values that share one type parameter also give a literal its type: the arguments of a generic
call, of a generic constructor, and of `min` and `max`, and the fields of a generic record. The
literal takes the type that the other values decide, whatever the order, as if the parameter had
that type: with `x: float64`, `min(x, 3)` and `min(0.1, x)` are `float64`, and `both([1], [x])` is
a `list[float64]` twice. This includes signs, arithmetic, collections, ternaries and `match`
expressions whose values are only literals. A sign before such a choice belongs to each value, so
`-(c ? 128 : 4)` is an `int8` where one is expected. When every value is a literal, a floating one
decides, then an integer beyond `int32`.
A literal that does not fit is error `E0380`; `both(small, 300)` does not make an `int8` wider. An
integer value does not turn a floating literal into an integer (`E0373`, or `E0307` for `min` and
`max`). The elements of a literal without a declared type have a common type instead
([SEP-009](009-collections.md)): `[small, 300]` is a `list[int32]`.

The parser can infer a declaration annotation from a literal when no explicit
annotation is present. It also creates a default AST value for some annotated
declarations without an initializer. Type compatibility and const enforcement
belong to semantic analysis.

`None` as a value belongs to `Option[T]`. An unannotated declaration such as
`let value = None` implicitly infers `Option[Unknown]` and takes its contained
type from the first assignment; a module that never assigns one is rejected,
because the binding has no type to compile. An explicit `Option[T]` annotation
is preferred when the contained type is known. `None` as a return annotation
remains the empty return type.

`byte` is an unsigned numeric value from `0` to `255`. `char` is one Unicode
scalar value and is distinct from both `byte` and `string`. A `string` is
immutable Unicode text; see [Strings and Bytes](005-strings.md) for its UTF-8,
length, ownership, and iteration contract.

## Examples

```sigil
let octal: int32 = 0o17
let mask: int64 = 0xff
let ratio: float64 = 1.5e2
let imaginary: complex = 3i
let data: byte = b'X'
let label: string = 'sigil'
let callback: Callable[int32, int32] = lambda value: int32 -> int32 => value
```

## Numeric casts

A primitive type name followed by a parenthesised expression is a numeric
cast. The parser produces a `CAST_EXPRESSION` node (see
`src/parser/primary_expressions.py`). The supported cast spellings are:

| Cast | Accepts |
|---|---|
| `byte(x)` | integer- or float-valued `x`, checked to `0..255` |
| `int8(x)`, `int32(x)`, `int64(x)` | integer- or float-valued `x` |
| `float32(x)`, `float64(x)` | integer- or float-valued `x` |
| `complex(x)` | real component `x`; imaginary component defaults to `0.0` |

`complex` also accepts two positional components or named `real` and `imag`
components. Each component may be `byte`, `int8`, `int32`, `int64`, `float32`,
or `float64`; missing components default to `0.0`, and components are stored
as `float64`. A complex value cannot be cast to a real, string, or boolean
type.

> **Accepted change, not implemented:** [SEP-095](095-complex-numbers-as-elements.md) adds
> `complex.parse`, text input for `complex(...)`, the methods `real`, `imag` and `conjugate`, and
> `complex` as an element of collections and matrices. The text above is what the compiler does
> today.

Conversions to `byte` trap when the value is negative, at least `256`, NaN,
or otherwise outside the byte range. They never wrap modulo `256`. Binary
integer arithmetic with a `byte` zero-extends it to `int32` or to `int64`
when the other operand is `int64`. Right shifts zero-fill. Binary shifts
involving a `byte` and compound shifts on a `byte` trap for counts outside
`0..31`. Compound shifts on a `byte` compute in 32 bits and trap if the
result is outside `0..255`. Integer power rejects negative exponents and
traps on overflow. See [SEP-004](004-operators.md) for operator semantics.

```sigil
let pi: float64 = 3.14
let truncated: int32 = int32(pi)
let widened: float32 = float32(truncated)
let bytes: byte = byte(255)
```

## Edge cases

- `int` and `float` are aliases, not separate primitive types.
- The suffix `i` makes a complex literal. A program can declare other suffixes;
  see [SEP-020](020-custom-numeric-literals.md).
- `None` and `Ellipsis` are literal/type spellings, not string values.
- A custom type name must resolve to a declared class, record, or protocol
  during semantic analysis.

## See also

- [Variables](002-variables.md) for annotation and inference positions.
- [Functions](007-functions.md) for parameter and return annotations.
- [Strings](005-strings.md) for string literal details.

## Revision history

### Update — 2026-12-28

- Indexed primitive types under both language fundamentals and the type system. Linked
  operators and custom literals.

### Update — 2026-12-30

- Linked the accepted complex number changes of SEP-095.

### Update — 2026-12-31

- Linked the rules of SEP-004 for constant expressions with bit and shift operators, which now take
  the declared type as literal arithmetic does (#823).
- Changed the rule that a `byte` takes only byte literals: it now also takes an integer literal or
  constant expression from `0` to `255`, and a value outside is `E0380`. A variable still needs
  `byte(x)`.
