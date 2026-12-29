---
sep: 031
status: implemented
proposed: 2026-09-22
approved: 2026-09-23
implemented: 2026-09-28
superseded-by:
categories: [fundamentals]
depends-on: [003]
related: [020]
---
# Numeric Literal Separators

> **Status:** implemented. Numeric separators work across the compiler pipeline,
> and the normative grammar defines their valid placement.

**Guide:** [Values and Primitive Types](../lang/01-basics/03-values.md). **Example:** [`03-primitive-types.sl`](../examples/01-basics/03-primitive-types.sl).

## Motivation

Large numeric literals are difficult to review when written as an uninterrupted
sequence of digits. Separators improve readability without changing the value
or type of a literal. The lexer already accepts separators in decimal, float,
and base-prefixed literals; this SEP defines their normative grammar and keeps
the language documentation aligned with the implementation.

## Syntax

An underscore may occur only between two digits of the literal. Decimal
integers and floating-point components use decimal digits. Binary, octal, and
hexadecimal integers use digits valid for their base. Float exponents allow a
sign before the exponent digits, but separators may only occur between those
digits.

```sigil
let million = 1_000_000
let mask = 0b1010_1010
let hex = 0xFF_FF
let ratio = 3.141_592
let scientific = 1.000_5e1_0
```

The normative productions in [`sigil.ebnf`](../../src/parser/sigil.ebnf) define
decimal, base-prefixed, floating-point, exponent, and complex forms. In
particular, each separator production requires a digit on both sides. Examples
such as `0x_FF`, `1_.2`, `1._2`, and `1e+_2` are invalid.

The lexer validates separator placement while retaining the original spelling
in the token. Numeric consumers remove separators before conversion. Custom
suffixes are parsed after the maximal valid numeric body as specified by
[SEP 020](020-custom-numeric-literals.md); an underscore between digits remains
part of the numeric body. Since identifiers begin with a letter, a malformed
underscore cannot start a custom numeric suffix.

## Semantics

Separators have no runtime representation and do not affect type inference,
constant folding, or code generation. The token preserves the source spelling;
numeric consumers remove separators before converting the value.

Valid placement is strictly between digits. These forms are invalid:

```sigil
let a = 1000_
let b = 1__000
```

Invalid placement produces the existing lexer syntax error. A stable `E0004`
code is a future diagnostics decision and is not part of the current lexer
contract. A leading underscore is not a numeric literal start; `_1000` is
tokenized as an identifier.

## Examples

```sigil
let budget = 10_000
let precise = 1_000.000_001
let exponent = 1_000.5e1_0
```

The token value for `1_000` remains `1_000`; conversion removes the separator
later in the pipeline.

## Edge cases

- Separators cannot start or end a literal, or occur consecutively.
- A separator cannot touch a base prefix, decimal point, exponent marker, or
  exponent sign.
- Prefix letters may be uppercase or lowercase; digits must be valid for the
  selected base.

## Alternatives considered

- Permit separators anywhere and rely on numeric parsing to reject malformed
  values. Rejected because it produces poor source locations and ambiguous
  tokenization with identifiers.
- Remove underscores from token spelling. Rejected because diagnostics and
  tooling should retain the original source text; numeric consumers normalize
  the value when converting it.

## Status

Implemented across lexer, parser, analyzer, and codegen. The lexer rejects
separators outside digit-to-digit boundaries and retains the original token
spelling; analyzer and codegen normalize separators only when converting
numeric values. Invalid placement uses the existing lexer syntax error.

## See also

- [Primitive Types](003-primitive-types.md)
- [Custom Numeric Literals](020-custom-numeric-literals.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked numeric separators to primitive literals and custom numeric syntax.
