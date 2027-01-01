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
`int32`, or an `int64` above that range, and takes `byte`, `int8` or `int64`
where that type is expected. Each use type-checks the conversion for its
payload type, and the conversion result must be assignable to the declared type.
A value outside the range of the type that receives it is reported as `E0380`
with the value and the type, and a value above the `int64` range is always
rejected.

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

The result type may be a number, `bool`, `complex`, `char`, `string`, a tuple,
list, set, map, matrix, record, enum, `Option` or `Result`. A conversion may use
operators, comparisons, conditionals, `match`, casts, template strings,
collection and record literals, enum variants, methods of a value, constants and
functions of the declaring module, and the built-ins `Ok`, `Err`, `abs`, `min`,
`max`, `len`, `sum`, `some`, `every`, `hash`, `clone` and `reversed`. Any other
expression, such as a lambda or a member of an imported module, is `E0383`; a
function of the declaring module can hold it. A use is `E0383` when its scope
declares the name of a built-in that the conversion calls, because the expansion
would call that name instead.

A suffixed literal may appear wherever an expression may, including constants,
default arguments, `comptime`, `range` bounds and `match` patterns. As a pattern
it compares the subject with the conversion result, which must be a number,
`bool`, `char`, `byte` or `string`, and it does not count toward
exhaustiveness. Range pattern endpoints remain plain integers.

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

### Update — 2027-01-01

- Let the integer payload take the expected type, as the float payload does, so
  `int64` conversions accept values above the `int32` range. Programs that were
  rejected now compile; no accepted program changes meaning.
- Out-of-range payloads report the value and the type.
- Listed the result types and expressions a conversion supports, and defined
  suffixed literals as `match` patterns. These forms stopped the native compiler
  with an internal error before
  ([#873](https://git.rdenadai.dev/rdenadai/sigil/issues/873)). The Python
  reference compiler does not implement this update.
