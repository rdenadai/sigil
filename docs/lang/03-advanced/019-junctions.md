---
sep: 019
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Junctions

> **Status:** reserved

## Overview

Junctions represent multiple possible values or simultaneous requirements.
`any` models alternatives, while `all` models values that satisfy every
component. Their useful behavior is primarily a type-system operation.

## Aliases

The mathematical symbols `∃` and `∀` are lexer aliases for `any` and `all`
respectively. They produce the same `TokenKeyword` as the ASCII form. The
full alias table lives in [Operators](../01-basics/004-operators.md).

## Syntax

The grammar defines expression forms with one expression argument:

```sigil
let possible = any(1)
let guaranteed = all(1)
```

The grammar does not define `any[T]`, `all[T]`, comma-separated junction
arguments, or junction type annotations. Those forms remain design notation.

## Semantics

An `any` value should succeed when at least one alternative succeeds. An `all`
value should preserve the requirements of every component. Boolean collapse
and type narrowing are expected to happen at analysis boundaries, not during
parsing.

## Status

`any` and `all` are reserved now; junction expressions and types are not
parsed. The grammar lists the keywords in `junction_expression`, but current
parser and type-checker support is absent.

## Edge cases

- The grammar's `any` and `all` forms take exactly one expression inside
  parentheses.
- `and` and `or` are ordinary logical operators, not junction constructors.
- A junction is not a collection literal and does not use square brackets.

## See also

- [Operators](../01-basics/004-operators.md) for the math alias table.
- [Collections](../02-intermediate/009-collections.md)
- [Match expressions](../02-intermediate/015-match.md)
