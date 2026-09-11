# Linear and Affine Values

> **Status:** reserved

## Overview

Linear and affine qualifiers describe use counts. A linear value must be
consumed exactly once; an affine value may be consumed at most once. The
qualifiers belong in type positions.

## Syntax

The grammar accepts `linear`, `affine`, `count`, and `at_least` as type
qualifiers:

```sigil
let file: linear File = open('data.txt')
let buffer: affine Buffer = load_buffer()
```

## Semantics

The checker should track moves, returns, storage, and calls. A second use of a
linear or affine value should be rejected after consumption. A linear value
that reaches scope exit unused should also be rejected. Runtime representation
and destruction are separate from the static use-count check.

## Status

Linear values are consumed exactly once; affine values at most once. The type
checker and runtime ownership model are not implemented. The qualifiers are
present in grammar but have no current enforcement.

## Edge cases

- A qualifier applies to one `type`, so `linear list[File]` qualifies the list
  type rather than changing list syntax.
- Assignment, return, and argument passing can all transfer ownership once
  checking exists.
- `count` and `at_least` are reserved qualifiers with no documented counting
  rules yet.

## See also

- [Variables](../01-basics/02-variables.md)
- [Functions](../01-basics/07-functions.md)
- [Regions and cleanup](21-regions.md)
