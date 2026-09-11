# Algebraic Effects

> **Status:** reserved

## Overview

Effects declare named operations. A computation can perform an operation, and
a handler can intercept it. Handlers may eventually resume the suspended
computation or abort it.

## Syntax

The grammar defines effect declarations, effect statements, and perform calls:

```sigil
effect IO:
  fn request(url: string) -> string

fn fetch(url: string) -> string:
  return perform IO(url)

effect IO:
  let response = fetch('http://api.local')
```

`handle`, `resume`, and `abort` have grammar productions or design names but
are not part of the `statement` and `expression` alternatives used by current
parser.

## Semantics

`perform` transfers control to the nearest handler for the requested effect.
Resuming continues the operation's suspended computation; aborting terminates
it with an optional value. Effect typing should make required operations
visible in function signatures once implemented.

## Status

Effect typing, continuation behavior, handlers, and parser support are not
implemented. The effect declaration and effect statement shapes are reserved
by the grammar.

## Edge cases

- Effect operation declarations use method-signature syntax and no body.
- `perform` takes an effect type name followed by a call argument list.
- An effect statement is a block form and is distinct from an effect
  declaration.
- Handler syntax must not be documented as parser-supported until it is added
  to the statement grammar.

## See also

- [Functions](../01-basics/07-functions.md)
- [Try and Result](../03-advanced/17-result-and-try.md)
- [Regions and cleanup](22-regions.md)
