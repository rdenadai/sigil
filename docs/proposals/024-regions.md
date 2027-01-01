---
sep: 024
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
categories: [memory]
depends-on: []
related: [025]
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

### Linear variables

The check of `linear` and `affine` variables ([SEP-025](025-linear-types.md)) must
know both words, as part of this SEP:

- `defer tx.close()` finishes `tx` on every path that leaves the block, so none of
  them needs to end it again.
- `errdefer tx.rollback()` finishes `tx` on the paths that leave with an error. `try`
  with an open `tx` is then allowed, and the other paths still have to end it.
- After either line, another call that ends `tx` on the same path is an error.

## Status

Region ownership, escape checking, cleanup semantics, and parser support are
not implemented. Region statements, allocation expressions, and cleanup
statements are reserved by the grammar.

## Edge cases

- A region block is a statement block and requires indentation.
- `defer` and `errdefer` take expressions, not statement blocks.
- `to_heap` and `to_region` each take one expression.
- Returning a region-owned value requires an explicit valid escape strategy.

## See also

- [Control flow](006-control-flow.md)
- [Functions](007-functions.md)
- [Linear and affine values](025-linear-types.md)

## Revision history

### Update — 2026-12-28

- Linked the reserved cleanup design to linear values for future ownership review.
