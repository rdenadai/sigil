---
sep: 024
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Regions and Cleanup

> **Status:** reserved

## Overview

Regions group allocations under an explicit lifetime. `defer` schedules normal
cleanup, while `errdefer` schedules cleanup for an error path. Values that must
outlive a region can be moved to the heap or another region.

## Syntax

The grammar defines named region blocks, allocation, heap escape, region escape,
and cleanup statements:

```sigil
fn process(path: string) -> Image:
  region scratch:
    defer log('release scratch')
    errdefer log('load failed')
    let buffer: Buffer = alloc to region create_buffer()
    let image = extract_thumbnail(buffer)
    return to_heap image
```

`alloc` optionally accepts the literal words `to region`; it does not take a
region name or comma in grammar. `to_region expression` is the explicit region
conversion form.

## Semantics

Allocation should bind a value to the active region. Leaving the region should
run deferred cleanup in reverse registration order. `errdefer` should run only
when control exits through an error path. Heap or region conversion should
reject values that still contain shorter-lived references.

## Status

Region ownership, escape checking, cleanup semantics, and parser support are
not implemented. Region statements, allocation expressions, and cleanup
statements are reserved by the grammar.

## Edge cases

- A region block is a statement block and requires indentation.
- `defer` and `errdefer` take expressions, not statement blocks.
- `to_heap` and `to_region` each take one expression.
- Returning a region-owned value requires an explicit valid escape strategy.
- `defer` and `errdefer` have to count as a way to finish a `linear` variable
  ([SEP-025](025-linear-types.md)).

## See also

- [Control flow](006-control-flow.md)
- [Functions](007-functions.md)
- [Linear and affine values](025-linear-types.md)
