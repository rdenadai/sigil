# Intermediate Features

## Overview

This section covers syntax layered on the basic expression, binding, and
layout rules. Pages retain their individual compiler status.

## Syntax

- [009. Collections](009-collections.md)
- [010. Ranges](010-ranges.md)
- [011. Pipe operator](011-pipe.md)
- [012. Classes](012-classes.md)
- [013. Modules and imports](013-modules.md)
- [014. Decorators](014-decorators.md)
- [015. Match](015-match.md)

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
