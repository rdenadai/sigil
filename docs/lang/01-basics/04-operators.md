# Operators and Assignment

> **Status:** parser, analyzer, and native code generation implemented for
> arithmetic, comparison, logical, bitwise, shift, and compound assignment
> operators within their supported numeric domains. Integer and byte values
> support bitwise and shift operations; float and complex support only their
> applicable arithmetic and comparison operations. `**`, `//`, and `%` are
> lowered only for integer operands. Postfix `x++` and `x--` are parsed but
> not lowered; `**=` is semantically rejected.

## Reserved operators

The compound operator `**=` is lexed and parsed but rejected by the semantic
analyzer.
Postfix `x++` and `x--` are accepted by the parser but not yet lowered by the
native code generator. Rewrite them as `x := x + 1` and `x := x - 1` until
postfix lowering lands.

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
comparisons bind more tightly than `and`, then `or`; range binds below those
logical layers. Pipe chains are parsed after assignment expressions.

## Semantics

`=` initializes a declaration or performs the first write to a target. `:=`
reassigns an initialized target and evaluates to the assigned value. Compound
operators also require an initialized target. For `Option[T]`, compounds apply
to the payload and trap when the value is `None`. Valid assignment targets are
identifiers and member accesses. `++` and `--` are postfix unary nodes; the
current parser does not accept prefix forms.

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

- [Ranges](../02-intermediate/09-ranges.md) for `..` and `..=`.
- [Pipe operator](../02-intermediate/10-pipe.md) for `|>`.
- [Variables](02-variables.md) for declaration and assignment forms.
