---
sep: 020
status: implemented
proposed: 2026-09-11
approved: 2026-10-07
implemented: 2026-10-07
superseded-by:
categories: [fundamentals, numerical-computing]
depends-on: [003, 013]
related: [031]
---
# Custom Numeric Literals

> **Status:** implemented. Numeric suffix declarations expand in their defining
> module and are activated elsewhere through named imports.

**Guide:** [Custom Numeric Literals](../lang/03-advanced/05-custom-literals.md). **Example:** [`19-custom-numeric-literals.sl`](../examples/03-advanced/19-custom-numeric-literals.sl).

## Overview

Custom numeric literals attach an identifier suffix to an integer or floating
number. A module-level `literal` declaration associates the suffix with a result
type and conversion expression. The expression expands at each use; it is not
executed by a compile-time evaluator.

## Syntax

The grammar recognizes an integer or float followed immediately by an
identifier suffix:

```sigil
# units.sl
record Meter:
    value: float64

export literal m: Meter = Meter { value: $value }
export literal s: float64 = $value

# main.sl
from units import m as distance_unit, s
fn main() -> None:
    let distance = 10distance_unit
    let elapsed = 1.5s
```

`$value` denotes numeric payload and must occur at least once in a conversion;
repeated occurrences are allowed. It is typed as the number written in its place
would be: a floating-point form takes the floating type its use expects, such as
the declared result type, and is a `float32` elsewhere; an integer form is an
`int32`. Each use type-checks the conversion for its
payload type, and the conversion result must be assignable to the declared type.

## Semantics

Suffix declarations are module-scoped, visible throughout the module regardless
of source order, and occupy a namespace separate from ordinary values. A suffix
is private unless declared with `export literal`. `from module import suffix`
activates it; `import module` alone does not. `as` renames the suffix spelling
only and does not change conversion or scale. Named imports may import both
same-spelled values and suffixes into their separate namespaces.

The conversion expression resolves names in its declaring module, including
private helpers and types. It expands at each use, with each `$value` replaced by
the numeric payload; normal evaluation rules apply to the conversion expression.
Direct and mutual recursive expansions are rejected.

Unary minus directly applied to a custom literal, with or without whitespace,
negates the payload before conversion: `-10m` passes `-10` to `$value`.
Parentheses escape this rule: `-(10m)` negates the conversion result. Thus, for
a numeric conversion, `50m - 10m` computes 40 and `50m - (-10m)` computes 60.
Record operator overloading is not part of SEP-020.

The exact suffix `i` remains reserved for imaginary literals, so `10i` and
`1.5i` retain their complex meaning and `literal i: ...` is rejected. Other
identifier suffixes, including `im`, are available. Unknown suffixes, duplicate
declarations, conflicting imports, missing `$value`, and `$value` outside a
literal declaration are diagnosed.

## Status

Suffix declarations and uses are supported by the lexer, parser, analyzer,
module system, and LLVM codegen. The executable coverage program is
[`19-custom-numeric-literals.sl`](../examples/03-advanced/19-custom-numeric-literals.sl).

## Edge cases

- `10m` is one custom numeric literal, not an integer followed by a variable.
- The suffix must match the grammar's identifier rules.
- `1.5scale` has a `float64` payload where the conversion expects a `float64`,
  and a `float32` payload elsewhere. A trailing decimal point remains a float,
  matching the existing numeric grammar.
- Numeric separators remain between digits in the number body; an underscore
  that cannot be a separator is not reinterpreted as a suffix, because grammar
  identifiers begin with a letter.
- `i` remains complex syntax. Other suffixes are resolved by exact name.
- Importing a suffix does not scale its conversion. Define the desired
  conversion explicitly.

## See also

- [Primitive types](003-primitive-types.md)
- [Variables](002-variables.md)
- [Records](016-records.md)
- [Numeric Literal Separators](031-numeric-literal-separators.md)

## Revision history

### Update — 2026-12-28

- Recorded primitive types and modules as prerequisites for custom numeric literals.
