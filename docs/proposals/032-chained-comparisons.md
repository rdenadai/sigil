---
sep: 032
status: proposed
proposed: 2026-09-22
approved:
implemented:
superseded-by:
---
# Chained Comparisons

> **Status:** proposed

## Motivation

Range checks and ordered predicates are clearer when written as one expression:
`0 < value < 100`. The current grammar accepts repeated comparison operators,
but ordinary left-associative AST construction treats this as `(0 < value) <
100`, which is not the intended meaning.

## Syntax

Chaining is allowed for the ordered comparison operators already defined by the
language:

```sigil
if 0 < value < 100:
    print('in range')

if low <= middle <= high:
    print('ordered')
```

Equality operators are not chainable:

```sigil
if a == b == c:  # invalid
    pass
```

## Semantics

A chain of `n` comparisons becomes a conjunction of adjacent comparisons. Each
operand is evaluated once, including middle operands with side effects:

```sigil
0 < read_value() < 100
```

is equivalent to the conceptual form:

```sigil
let temporary = read_value()
0 < temporary and temporary < 100
```

Lowering must create hygienic temporaries before type checking and code
generation. The representation may be an AST node or a later IR construct; the
source-visible scope must not contain the generated binding. Evaluation is
left-to-right: each comparison is checked before the next operand is evaluated,
and the conjunction short-circuits on the first false result.

Supported operators are `<`, `<=`, `>`, and `>=`. Mixed directions such as
`0 < value > -10` are accepted because each adjacent comparison is independent.
`==`, `!=`, `in`, `is`, and their existing variants remain ordinary binary
comparisons and cannot occur in a chain. Parentheses remain the escape hatch
when a user intends nested binary comparisons.

## Examples

```sigil
if low <= value and value <= high:
    print('equivalent explicit form')

if 0 < read_value() < 100:
    print('read_value is called once')
```

The first form remains valid and is the explicit spelling of the lowered form.

## Edge cases

- A chain with one comparison keeps its existing binary-expression behavior.
- Equality or membership operators inside a chain produce a parse or semantic
  diagnostic rather than silently changing meaning.
- The right operand of a failed comparison is not evaluated.

## Alternatives considered

- Build nested binary comparison nodes and special-case them in the analyzer.
  Rejected because the intended boolean semantics would leak into codegen and
  every later consumer of expression trees.
- Evaluate middle operands more than once. Rejected because it changes existing
  expression behavior and is unsafe for effectful calls.

## Open questions

- Whether generated temporaries are represented explicitly in the AST or in a
  later lowering IR remains an implementation decision.

## Status

The feature is proposed. Implementation must preserve the existing comparison
operator set and align with the precedence layers in
`src/parser/sigil.ebnf` and `src/parser/expressions.py`.

## See also

- [Operators and Assignment](004-operators.md)
- [Control Flow](006-control-flow.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
