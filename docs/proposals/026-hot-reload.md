---
sep: 026
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
categories: [toolchain]
depends-on: [002, 007]
related: [013]
---
# Hot Reload

> **Status:** reserved

## Overview

Hot reload keeps selected bindings or functions live while code changes. A
`live` binding survives replacement, while a `reloadable` function accepts a
new body. `live` combines only with `let` or `const`; `var` remains reserved.

## Syntax

```sigil
live const cache: map[string, int32] = {}

reloadable fn lookup(key: string) -> int32:
  let next: int32 = cache.get(key, 0) + 1
  cache.set(key, next)
  return next

fn main() -> None:
  print(lookup('users'))  # 1
  print(lookup('users'))  # 2, state survived in cache
```

## Semantics

Reloading preserves live state and routes new calls to the replacement
function. Existing calls complete on the old body. State versioning and
migration are required when a declaration's shape changes.

`const` freezes the binding, not the contents of the map. `get(key, default)`
returns the stored value or fallback. `set(key, value)` updates or inserts a
value without rebinding the live map.

## Status

State versioning, migration, in-flight calls, and parser/runtime support are
not implemented. `live` is a storage modifier for `let` or `const`, and
`reloadable` is an optional function modifier in the grammar.

## Edge Cases

- `live` qualifies the binding; it does not make every referenced value live.
- A changed live variable type requires migration or rejection.
- Replacing a function does not change the behavior of in-flight calls.
- `live var` is not valid syntax; `var` remains reserved.

## See Also

- [Variables](002-variables.md)
- [Functions](007-functions.md)
- [Collections](009-collections.md)

## Revision history

### Update — 2026-12-28

- Classified the reserved reload design as tooling and linked the module model.
