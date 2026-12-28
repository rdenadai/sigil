---
sep: 032
status: implemented
proposed: 2026-09-22
approved: 2026-10-05
implemented: 2026-10-05
superseded-by:
categories: [fundamentals]
depends-on: [004]
related: [047]
---
# Chained Comparisons

> **Status:** implemented. Ordered comparison chains evaluate each operand
> once and short-circuit from left to right.

**Guide:** [Operators](../lang/01-basics/05-operators.md). **Example:** [`09-chained-comparisons.sl`](../examples/01-basics/09-chained-comparisons.sl).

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

has the conceptual form:

```sigil
let temporary = read_value()
0 < temporary and temporary < 100
```

The implementation represents a chain as one AST node with ordered operands
and operator tokens. Codegen carries middle values in SSA, without creating
source-visible bindings or heap temporaries; an operand on the heap keeps
one reference until its last comparison. Evaluation is left-to-right: each
comparison is checked before the next operand is evaluated, and the chain
short-circuits on the first false result.

Supported operators are `<`, `<=`, `>`, and `>=`, on every type that has an
order ([SEP-004](004-operators.md)): numbers, characters, strings, tuples of them, and
classes with `compare`, as in `c'0' <= letter <= c'9'`. All operands have one type. Mixed directions such as
`0 < value > -10` are accepted because each adjacent comparison is independent.
`==`, `!=`, `in`, `is`, and their existing variants remain ordinary binary
comparisons and cannot occur in a chain. Parentheses remain the escape hatch
when a user intends nested binary comparisons. A chain with any other comparison
operator is rejected by the parser at the offending operator.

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
- Equality, membership, and identity operators inside a chain produce a parser
  diagnostic at the offending operator.
- The right operand of a failed comparison is not evaluated.

## Alternatives considered

- Build nested binary comparison nodes and special-case them in the analyzer.
  Rejected because the intended boolean semantics would leak into codegen and
  every later consumer of expression trees.
- Evaluate middle operands more than once. Rejected because it changes existing
  expression behavior and is unsafe for effectful calls.

## Status

The parser, analyzer, LLVM codegen, and native examples support ordered
comparison chains. Tests cover single evaluation, evaluation order,
short-circuiting, integer, floating-point, character, and string comparisons, and
rejection of
non-chainable operators. Equality, membership, and identity remain binary.

## See also

- [Operators and Assignment](004-operators.md)
- [Control Flow](006-control-flow.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked chained comparisons to operator evaluation and contract expressions.
