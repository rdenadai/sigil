# Hot Reload

> **Status:** reserved

## Overview

Hot reload keeps selected declarations or state live while code changes. A
`live` variable is intended to survive replacement, while a `reloadable`
function is intended to accept a new body.

## Syntax

Both forms are present in declaration grammar:

```sigil
live var cache: map[string, int32] = {}

reloadable fn process(key: string) -> int32:
  return cache.get(key).unwrap_or(0) + 1
```

## Semantics

Reloading should preserve live state and route new calls to the replacement
function. Existing calls need a defined policy, such as completing on the old
body. State versioning and migration are required when a declaration's shape
changes.

## Status

State versioning, migration, in-flight calls, and parser/runtime support are
not implemented. `live` is a variable qualifier and `reloadable` is an
optional function modifier in the grammar.

## Edge cases

- `live` qualifies a variable declaration; it does not make every referenced
  value persistent.
- `reloadable` precedes `fn` or `function`.
- Replacing a function does not define how in-flight calls behave.
- A changed live variable type requires migration or rejection; grammar does
  not decide which.

## See also

- [Variables](../01-basics/02-variables.md)
- [Functions](../01-basics/07-functions.md)
- [Regions and cleanup](22-regions.md)
