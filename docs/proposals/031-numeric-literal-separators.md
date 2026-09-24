---
sep: 031
status: partial
proposed: 2026-09-22
approved: 2026-09-23
implemented:
superseded-by:
---
# Numeric Literal Separators

> **Status:** partial. Numeric separators work in the lexer, analyzer, and
> codegen; the normative grammar still needs the separator contract.

## Motivation

Large numeric literals are difficult to review when written as an uninterrupted
sequence of digits. Separators improve readability without changing the value
or type of a literal. The current lexer already accepts separators in decimal,
float, and base-prefixed literals; this SEP records the language contract and
the remaining parser/documentation alignment.

## Syntax

An underscore may occur between two digits in an integer or floating-point
literal, including base-prefixed integer literals when those prefixes exist in
the lexer.

```sigil
let million = 1_000_000
let mask = 0b1010_1010
let hex = 0xFF_FF
let ratio = 3.141_592
```

The current literal forms remain authoritative:

```text
integer_literal = digit, { digit }, [ integer_suffix ];
float_literal = digit, { digit }, dot, digit, { digit }, [ integer_suffix ];
```

The lexer validates separator placement while retaining the original spelling
in the token. Numeric consumers remove separators before conversion. Suffix
parsing remains unchanged.

## Semantics

Separators are removed during lexing. They have no runtime representation and
do not affect type inference, constant folding, custom numeric suffixes, or
code generation.

Valid placement is strictly between digits. These forms are invalid:

```sigil
let a = _1000
let b = 1000_
let c = 1__000
```

Invalid placement produces the existing lexer syntax error. A stable `E0004`
code is a future diagnostics decision and is not part of the current lexer
contract.

## Examples

```sigil
let budget = 10_000m
let precise = 1_000.000_001
let exponent = 1_000.5e1_0
```

The token value for `1_000` remains `1_000`; conversion removes the separator
later in the pipeline.

## Edge cases

- Separators cannot start or end a literal, or occur consecutively.
- A separator cannot replace the boundary between a number and its suffix.
- Base prefixes and their digit validation remain the lexer contract; the EBNF
  must be corrected to describe the forms already accepted by the scanner.

## Alternatives considered

- Permit separators anywhere and rely on numeric parsing to reject malformed
  values. Rejected because it produces poor source locations and ambiguous
  tokenization with identifiers.
- Preserve underscores in token values. Rejected because all later compiler
  stages should continue to see the existing normalized numeric representation.

## Open questions

- Should hexadecimal floating-point literals be added in the same change, or
  remain outside this SEP until their literal syntax is specified?
- Should the lexer expose the raw spelling for formatter and diagnostic use?

## Status

The lexer portion is partial: scanning and focused tests already exist. The
normative grammar in `src/parser/sigil.ebnf` and stable diagnostic mapping
remain outstanding.

## See also

- [Primitive Types](003-primitive-types.md)
- [Custom Numeric Literals](020-custom-numeric-literals.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
