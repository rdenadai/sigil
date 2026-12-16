---
sep: 004
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-20
superseded-by:
---
# Operators and Assignment

> **Status:** implemented
> documented operators, unary expressions, and homogeneous ternaries.

## Reserved operators

The compound operator `**=` is lexed and parsed but rejected by the semantic
analyzer.
Postfix `x++` and `x--` are lowered by the native code generator and return the
old value before storing the update.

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
to the payload and trap when the value is `None`. Valid assignment targets are
identifiers and member accesses. `++` and `--` are postfix unary nodes; the
current parser does not accept prefix forms. Destructuring assignment also
accepts tuple and record patterns as targets.

Prefix `not` accepts `bool`. Prefix `-` accepts signed numeric values; `byte`
is intentionally rejected because it is unsigned. Integer negation traps on
signed overflow, while floating-point and complex values use their LLVM
arithmetic representation. Prefix `~` accepts `int8`, `int32`, and `int64`;
`byte` is intentionally rejected. Postfix updates return the old value, then
store the checked integer or floating-point increment/decrement.

`in` and `∈` search strings for a substring, lists, sets and arrays for an
equal element, and maps for an equal key or value. Range membership respects
the bounds, direction, inclusivity, and step. `not in` negates the result.
Needles may use the same type as the stored element, a supported numeric
widening, or promotion into an optional element. Other type combinations
are rejected during analysis.

`is` compares reference identity for class instances, collections, iterators
and ranges. It compares equal-typed primitive values by value. `x is None`
checks for absence when `x` is optional; a non-optional, non-`None` value is
never `None`. `is not` negates the result. Other identity comparisons are
rejected during analysis.

Ternaries evaluate only their selected branch. Branches must produce one
representable result type after existing numeric promotion; `none` and
`Union[...]` results are rejected. Generic Union lowering and heterogeneous
ternaries are planned separately.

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
- A comparison can be chained syntactically; its runtime meaning is not
  defined by the parser.
- An assignment to a literal or other non-target expression is rejected.
- `|>` and `..` have dedicated reference pages because their operands have
  additional parser rules.

## See also

- [Ranges](010-ranges.md) for `..` and `..=`.
- [Pipe operator](011-pipe.md) for `|>`.
- [Variables](002-variables.md) for declaration and assignment forms.
