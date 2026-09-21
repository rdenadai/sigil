---
sep: 020
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Custom Numeric Literals

> **Status:** reserved

## Overview

Custom numeric literals attach an identifier suffix to an integer or floating
number. A future literal declaration can associate that suffix with a domain
type and compile-time expansion rule.

## Syntax

The grammar recognizes a number followed immediately by an identifier:

```sigil
let distance: Meter = 10m
let ratio: float64 = 1.5scale
```

The `literal` declaration and `$value` placeholder shown in older design notes
are not productions in `sigil.ebnf`; use the literal form above when describing
grammar-recognized syntax.

## Semantics

The suffix is intended to select a compile-time conversion or constructor. The
numeric portion remains the literal payload. Resolution should reject unknown,
ambiguous, or conflicting suffixes.

## Status

Suffix resolution, literal declarations, duplicate suffix diagnostics, and
parser support are not implemented. The grammar contains the reserved
`custom_numeric_literal` shape.

## Edge cases

- `10m` is one custom numeric literal, not an integer followed by a variable.
- The suffix must match the grammar's identifier rules.
- `1.5scale` follows the float form; a decimal point without digits is not a
  float literal in the grammar.
- A suffix does not by itself establish a type or conversion.

## See also

- [Primitive types](../01-basics/003-primitive-types.md)
- [Variables](../01-basics/002-variables.md)
- [Records](016-records.md)
