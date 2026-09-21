---
sep: 027
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Hygienic Macros

> **Status:** reserved

## Overview

Macros transform syntax before ordinary analysis. Hygienic expansion prevents
names introduced by a macro from accidentally capturing names at the call site.

## Syntax

```sigil
macro fn unless(condition, body):
  return quote:
    if not $condition:
      $body

unless n > 0:
  print('non-positive')
```

Macro declarations use `macro fn`. A trailing indented block supplies the last
macro argument, so statement macros can be called without parentheses.
`$parameter` splices the caller's syntax object inside a `quote:` block.

## Semantics

`quote:` preserves a block as syntax data for later expansion. A `$parameter`
splice inserts syntax from the call site without converting it to text.
Expansion preserves source spans and gives identifiers introduced by the macro
fresh hygienic bindings. Borrowed caller identifiers retain the caller's scope.

## Status

Macro expansion, hygiene, quote semantics, diagnostics, and parser support are
not implemented. Declaration, quote, splice, and statement-call forms are
reserved by the grammar.

## Edge Cases

- Macro parameters are identifiers, not typed function parameters.
- `$parameter` is valid only inside `quote:`.
- A trailing block fills the final macro parameter; other arguments are parsed
  as expressions.
- Quoted syntax is not executed during macro definition.
- Expansion order and recursive expansion limits remain unspecified.

## See Also

- [Functions](../01-basics/007-functions.md)
- [Decorators](../02-intermediate/014-decorators.md)
- [Expressions](../01-basics/004-operators.md)
