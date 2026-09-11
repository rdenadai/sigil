# Intermediate Features

## Overview

This section covers syntax layered on the basic expression, binding, and
layout rules. Pages retain their individual compiler status.

## Syntax

- [08. Collections](08-collections.md)
- [09. Ranges](09-ranges.md)
- [10. Pipe operator](10-pipe.md)
- [11. Classes](11-classes.md)
- [12. Modules and imports](12-modules.md)
- [13. Decorators](13-decorators.md)
- [14. Match](14-match.md)

## Semantics

The current parser builds syntax trees for the features marked `parser-only`.
Analyzer, code generation, and runtime behavior may still be incomplete. The
normative grammar can describe additional reserved syntax not dispatched by
the current parser.

## Examples

```sigil
let values = [1, 2, 3]
let first = 0..3
let doubled = 10 |> double
```

## Edge cases

- Read each page's status before treating an example as executable behavior.
- Collections, classes, and match are documented on their own pages and are
  not duplicated here.

## See also

- [Basic language reference](../01-basics/README.md)
- [Language reference index](../README.md)
