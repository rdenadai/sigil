# Hygienic Macros

> **Status:** reserved

## Overview

Macros transform syntax before ordinary analysis. Hygienic expansion should
prevent names introduced by a macro from accidentally capturing names at the
call site.

## Syntax

The grammar defines a macro declaration with ordinary or variadic parameters:

```sigil
macro identity(value):
  quote value

macro collect(...items):
  quote items
```

`quote expression` and `unquote expression` are the grammar's quote forms.
Backtick macro names, `#name` interpolation, and brace-delimited quoted
blocks are not productions in `sigil.ebnf`.

## Semantics

`quote` should preserve syntax as data for later expansion. `unquote` should
insert an evaluated syntax fragment. Expansion should preserve source spans and
apply hygiene to generated identifiers.

## Status

Macro expansion, hygiene, quote/unquote semantics, diagnostics, and parser
support are not implemented. Declaration and quote forms are reserved by the
grammar.

## Edge cases

- A variadic parameter uses `...` before its parameter name.
- Macro parameters are identifiers, not typed function parameters.
- Quoting an expression is not the same as executing it during macro
  definition.
- Expansion order and recursive expansion limits remain unspecified.

## See also

- [Functions](../01-basics/07-functions.md)
- [Decorators](../02-intermediate/12-modules-and-decorators.md)
- [Expressions](../01-basics/04-operators.md)
