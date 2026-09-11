# Control Flow

> **Status:** parser-only

## Overview

Conditional and loop statements are parsed into AST nodes. The parser supports
`if`, `else if`, `else`, `loop`, `for`, `break`, and `continue`. Execution,
loop-context checks, and condition typing are outside the parser.

## Syntax

```text
if_statement   = 'if', expression, ':', block,
                 { 'else', 'if', expression, ':', block },
                 [ 'else', ':', block ]
loop_statement  = 'loop', [ expression ], ':', block
for_statement   = 'for', binding, [ ',', binding ], 'in', expression, ':', block
binding         = identifier | '_'
```

Each block starts on the following indented line. A `loop` without a condition
is syntactically valid. A `for` statement accepts one or two bindings.

## Semantics

The parser preserves the condition on an `if` or conditional `loop`, the
iterable on a `for`, and the statements in each indented body. `break` and
`continue` are standalone statement nodes. The parser does not determine
truthiness, iteration order, scope, or whether a jump occurs inside a loop.

## Examples

```sigil
if score > 0:
  print('positive')
else if score == 0:
  print('zero')
else:
  print('negative')

loop:
  break

for item in items:
  if item == none:
    continue
  print(item)
```

Indexed iteration is represented by the two bindings supplied by the source;
the meaning of the index is a runtime responsibility.

## Edge cases

- A missing `:` or indented body is a parse error.
- A third binding in a `for` header is invalid.
- `break` and `continue` parse even when semantic loop validation is not run.
- `else` must follow an `if` chain; `else if` is parsed as part of that chain.
- The EBNF includes other statement forms, but the current parser does not
  expose all of them through its statement dispatcher.

## See also

- [Comments and layout](01-comments-and-layout.md) for indentation rules.
- [Ranges](../02-intermediate/09-ranges.md) for a common `for` iterable.
- [Operators](04-operators.md) for conditions and assignment expressions.
