---
sep: 004
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-20
superseded-by:
categories: [fundamentals]
depends-on: [003]
related: [032, 059]
---
# Operators and Assignment

> **Status:** implemented. This covers every operator below, unary expressions,
> and ternaries.

**Guide:** [Operators](../lang/01-basics/05-operators.md). **Example:** [`04-operators.sl`](../examples/01-basics/04-operators.sl).

## Overview

Sigil parses arithmetic, comparison, logical, membership, identity, bitwise,
shift, assignment, range, pipe, and postfix increment/decrement operators.
Mathematical aliases are available for selected logical and membership
keywords.
Operator nodes preserve source order and operands; evaluation and type rules
belong to later compiler stages.

`+` is an arithmetic operator, not string concatenation. Use a backtick
template with interpolation to build a string from values.

## Syntax

```text
assignment       = '=' | ':=' | compound_assignment
comparison       = '==' | '!=' | '<' | '<=' | '>' | '>='
                 | 'in' | 'not in' | 'is' | 'is not'
coalesce         = '??'
safe_access      = '?.'
compound         = '+=' | '-=' | '*=' | '/=' | '//=' | '%=' | '**='
                 | '&=' | '|=' | '^=' | '<<=' | '>>='
unary            = 'not' | '-' | '~'
postfix          = '++' | '--'
```

The following mathematical symbols are aliases for the corresponding
keywords. They preserve the same precedence and AST token as their textual
forms:

| Symbol | Keyword |
|---|---|
| `∈` | `in` |
| `∧` | `and` |
| `∨` | `or` |
| `¬` | `not` |
| `∃` | `any` |
| `∀` | `all` |
| `λ` | `lambda` |

The parser uses precedence layers. Calls and member access bind tightly;
multiplication and division bind more tightly than addition and subtraction;
comparisons bind more tightly than `??`, then `and`, then `or`; range binds below those
logical layers. Pipe chains are parsed after assignment expressions.
`??` is right-associative; `?.` binds like member access.

## Semantics

`=` initializes a declaration or performs the first write to a target. `:=`
reassigns an initialized target and evaluates to the assigned value. Tuple and
record destructuring with `:=` is a statement rather than an expression; see
[SEP-033](033-surface-ergonomics.md). Compound
operators also require an initialized target. For `Option[T]`, compounds apply
to the payload and trap when the value is `None`. The operands follow the
rules of the binary operator, and the target must be able to hold the result:
`x += 2i` needs a `complex` target (`E0300`). A `byte` with another integer is
computed in the wider type and traps when the target cannot hold the result.
Valid assignment targets are
identifiers and member accesses. `++` and `--` are postfix unary nodes; the
current parser does not accept prefix forms. Destructuring assignment also
accepts tuple and record patterns as targets.

Prefix `not` accepts `bool`. Prefix `-` accepts signed numeric values; `byte`
is intentionally rejected because it is unsigned. Integer negation traps on
signed overflow, while floating-point and complex values use their LLVM
arithmetic representation. Prefix `~` accepts `int8`, `int32`, and `int64`;
`byte` is intentionally rejected. A literal behind `~` takes the type of the
other operand, as one behind `-` does: `a & ~1` works for an `int64`, and its value must fit
that type. So does arithmetic made only of
literals (`+ - * / // % **` under any signs): `a == -6 + 0` works for an `int64`, and only the final
value must fit, or it is `E0380`. The same holds where a type is declared, in a result and in an
argument, for the arms of `? :` and `match`, and for the values of a list, set or map and the bounds
of a range that hold another number: with an `int64` `n`, `[n, 2147483647 + 1]` is a `list[int64]`.

Integer literals under `& | ^ << >>`, alone or mixed with that arithmetic, follow the same rule,
beside an operand and where a type is declared: `a == 1 << 3`, `a & (6 | 1)`, `let x: int8 = 1 << 3`.
`&`, `|`, `^` and `~` are computed exactly. A shift runs in the width of the type it takes, as it
does at run time:

- the count must be from `0` to one less than the width, and the left operand must fit the type, or
  it is `E0380`: `let x: int8 = 1 << 8`, `(100 + 100) >> 1` for an `int8`;
- `<<` drops the bits that leave the width and can set the sign bit: `let x: int8 = 1 << 7` is
  `-128`, as `1 << 31` is the lowest `int32`;
- `>>` zero-fills the width: `-1 >> 1` is `127` for an `int8` and `int64.highest()` for an `int64`.

A `byte` takes integer literals from `0` to `255` wherever one is expected, also in a comparison,
`in` and a compound assignment (`b += 300` is `E0380`). In arithmetic with a `byte`, as in `b + 1`,
the literal stays `int32`. A float
type takes the value computed as an `int64`. A union that holds `int32` keeps the literals `int32`;
one that holds `int64`, `int8` or `byte` gives them that type.
Where `int8` is the only integer member of a union, a single literal takes it too, as in
`let u: Union[int8, string] = 127`, and a value outside `int8` is `E0380`. A literal that another
member already takes keeps that member. `byte` follows the same rule as the only integer member,
and with `byte` beside `int8` a single literal stays an error. Without a type to take, as in
`print(1 << 40)`, the literals keep their own type and a wrong count traps at run time.
Postfix updates return the old value, then
store the checked integer or floating-point increment/decrement.

`in` and `∈` search strings for a substring, lists, sets, arrays, and `tuple[T, ...]` for an
equal element, and maps for an equal key (values are searched with
`m.contains(value, by=MapPart.Value)`, see [SEP-009](009-collections.md#map-operations)). `x in 0..10` is true for the
numbers that a `for` loop over the range visits ([SEP-010](010-ranges.md)). An object answers with its method
`contains(self, value: T) -> bool` ([SEP-058](058-core-protocols.md#iteration)). `not in` negates the result.
Needles may use the same type as the stored element, a supported numeric
widening, or promotion into an optional element. An object may be of a subclass of
the element class, which may be generic. A literal takes the type of the other side ([SEP-009](009-collections.md#empty-and-ambiguous-literals)): `id in [1, 4]` works for an `int64`, and `[1] in rows` works for a
`list[list[int64]]`, and `Ok(1) in results` for a `list[Result[int32, string]]`. Other type
combinations are rejected during analysis.

`==` and `!=` compare tuples element by element, and records, options and
unions by content. Lists and arrays are equal when they have the same length
and equal elements in the same order. Sets are equal when they have the same
size and every element of one is in the other. Maps are equal when they have
the same size and every key maps to an equal value in both, in any order.
Elements use their own `==`, so a `NaN` element makes a collection unequal to
itself. Both operands must have the same collection type. When one operand is an `Option` or a union, the other can be a value that
it holds, `None`, or a narrower one: `person.get('age') == 41` is true only when there is a value,
it has that type, and the two are equal. [SEP-043](043-union-type-patterns.md#comparison) has the
rules. Membership tests widen a needle into a union element type the same way.

`<`, `<=`, `>`, and `>=` take two operands of the same type: a number other than
`complex`, a `char`, a `string`, a tuple of them, or an object whose class has
`compare`. Characters and strings follow the order of [SEP-005](005-strings.md),
and tuples and objects that of [SEP-058](058-core-protocols.md#order). No other type
has an order: not `bool`, records, or collections, nor a type parameter without a
bound such as `Comparable`. On a junction the comparison applies to each member. Strings have no `+`; a template
or `join` puts them together.

`+`, `-`, `*`, `/`, the prefix `-`, and their compound assignments also take an object
whose class has `add`, `subtract`, `multiply`, `divide`, or `negate`, a record that derives
the method, and a type parameter with the bound
([SEP-058](058-core-protocols.md#arithmetic)). Both operands have one type.

`is` compares reference identity for class instances, collections, iterators
and ranges. It compares equal-typed primitive values by value. `x is None`
checks for absence when `x` is optional; a non-optional, non-`None` value is
never `None`. After the test, a local `x` has the type of its value where it is not
`None` ([SEP-043](043-union-type-patterns.md#narrowing)). `is not` negates the result. When the right operand names a type,
as in `value is Point`, `is` tests the member that a union or an `Option` holds
([SEP-043](043-union-type-patterns.md)). Other identity comparisons are rejected
during analysis.

Ternaries evaluate only their selected branch. The result type follows the rule
for the arms of a `match`: numbers promote to one type, an empty literal takes
the type of the other branch, a `None` literal makes an `Option`
([SEP-009](009-collections.md#empty-and-ambiguous-literals)), and other
different types make a union. `condition ? 1 : 'a'` is a
`Union[int32, string]`, declared or not. Two `None` branches are error `E0373`,
and a call that returns None beside a value is error `E0300`.

### Quotient, remainder, and power

- Integer `//` rounds the exact quotient down. Integer `%` returns the
  corresponding remainder: `a = (a // b) * b + a % b` in exact arithmetic.
  A nonzero remainder has the divisor's sign. For example, `-7 // 2` is
  `-4` and `-7 % 2` is `1`. `//=` and `%=` use the same rules.
- Integer `//`, `%`, and integer `/=` trap on a zero divisor. Dividing a
  signed type's minimum by `-1` traps when the quotient cannot fit; the
  remainder by `-1` is always zero, including at that minimum. Constant
  folding uses the expression's own integer width before any result widening.
- Binary `/` on real operands returns a floating-point quotient without
  rounding to an integer. Integer `/=` retains an integer result by rounding
  toward zero. `byte` operands are unsigned; compound division and remainder
  trap if the result cannot fit the destination.
- For `float32` and `float64`, `//` floors the floating-point result of `/`.
  `%` starts with the floating-point truncated remainder and adds the divisor
  if it is finite and the nonzero remainder has the opposite sign. An exact
  zero remainder keeps the dividend's sign. Floating-point rounding applies
  to each step. `//=` and `%=` follow the same rules as the binary operators.
- `+`, `-`, `*`, and `/` between matrices, or a matrix and a number, apply to every
  element ([SEP-059](059-numeric-matrices.md)).
- Floating-point `**` uses real power (`powf` or `pow`), including fractional
  and negative exponents and the usual NaN or infinity results outside the
  finite real domain. At runtime, floating-point division by zero produces
  an infinity or NaN; floating-point `%` by zero produces NaN. Binary
  division and remainder still reject direct zero literals as divisors.

> **Accepted change, not implemented:** [SEP-095](095-complex-numbers-as-elements.md) makes a
> `complex` division by zero at run time give an infinity or a NaN, where it ends the program today,
> and adds `**` for `complex`.

### Shifts

`>>` and `>>=` are logical right shifts: they zero-fill for both signed
integers and bytes. For example, `int32(-4) >> 1` is `2147483646`.
A binary shift involving a `byte` allows counts from `0` through `31`
(see [SEP-003](003-primitive-types.md)). A compound shift on a `byte`
zero-extends the value to 32 bits, accepts the same counts, and traps if
the shifted result cannot fit in `byte`. For example, `byte(255)` shifted
right in place by `8` becomes `0`, and `byte(1)` shifted left in place by
`8` traps. Other shifts require counts from `0` through one less than the
width of the shifted value. Invalid counts trap before the shift. Left
shifts discard bits shifted out of the computation width.

## Examples

```sigil
let total = 2 + 3 * 4
let same = total == 14
let allowed = total >= 1 and total <= 10
let present = total in values
let mask = total << 2 | flags
total += 1
total := total * 2
total++
```

## Edge cases

- Prefix `++` and `--` are not parser-supported forms.
- `!` is reserved for the `![...]` array literal prefix; `!value` is
  rejected.
- `not in` and `is not` are two-token operators.
- `<`, `<=`, `>`, and `>=` can be chained, as in `0 < value < 10`; see
  [SEP-032](032-chained-comparisons.md).
- An assignment to a literal or other non-target expression is rejected.
- `|>` and `..` have dedicated reference pages because their operands have
  additional parser rules.

## See also

- [Ranges](010-ranges.md) for `..` and `..=`.
- [Pipe operator](011-pipe.md) for `|>`.
- [Variables](002-variables.md) for declaration and assignment forms.

## Revision history

### Update — 2026-12-28

- Recorded primitive types as the basis for operators and linked chained comparisons
  and matrix arithmetic.

### Update — 2026-12-30

- Linked the accepted complex division and power changes of SEP-095.

### Update — 2026-12-31

- Stated that a literal behind `~` takes the type of the other operand, which the native
  compiler did not do (#783). A value that does not fit that type is `E0380`.
- Stated that arithmetic made only of literals takes the type of the other operand, as a single
  literal does, which the native compiler did not do (#823). The arithmetic is then computed in
  that type: `i == 2147483647 + 1` with an `int32` `i` is `E0380`, where it compiled and failed at
  run time.
- Extended the rule for literal arithmetic to `& | ^ << >>` between integer literals (#823):
  `a == 1 << 3` and `let x: int8 = 1 << 3` were `E0300`. Compatibility: where such an expression is
  declared or used as an `int64`, a shift now runs in 64 bits, so `let a: int64 = 1 << 40` no
  longer traps and `let a: int64 = -1 >> 1` is `int64.highest()`, not `2147483647`. A wrong shift
  count where an integer type is declared is `E0380`, where it trapped at run time.
- Stated that arithmetic made only of literals also takes the type of the other values of a
  collection, choice or range, and of an `Option` or `Union` place (#834). Compatibility:
  `[n, -1 >> 1]` with an `int64` `n` now holds `int64.highest()`, not `2147483647`, and a literal
  expression that does not fit an `int32` value beside it in a list, set, map or range is `E0380`,
  where it trapped at run time.
- Stated that an integer literal takes `int8` where it is the only integer member of a union (#834).
  It was `E0300`. A literal or a literal arithmetic that a float or a wider integer member takes
  keeps that member.
- Changed the rule for `byte`: integer literals and literal expressions from `0` to `255` take it,
  where they were `E0300`. Compatibility: a literal outside that range in a compound assignment,
  such as `b += -1`, is now `E0380`. Arithmetic with a `byte` is unchanged.

### Update — 2027-01-01

- Fixed the arms of a `? :` or `match` between literals in an `int32` context (#839): an arm that
  does not fit is `E0380`, as a single expression is. It trapped at run time. An `int32` quotient
  that overflows still traps.
- Fixed a collection or tuple of literals on the left of `==` and `!=` (#839): it takes the element
  type of the right side, as one on the right does. `[[1]] == rows` was `E0300` for a
  `list[list[int64]]`.
