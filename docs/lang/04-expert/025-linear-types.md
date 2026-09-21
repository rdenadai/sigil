---
sep: 025
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Linear and Affine Values

> **Status:** reserved

## Overview

Linear and affine qualifiers describe ownership of a binding. A linear binding
must be consumed exactly once; an affine binding may be consumed at most once.
The qualifier belongs before `let` or `const`.

## Syntax

```sigil
linear let file: File = open('data.txt')
affine let buffer: Buffer = load_buffer()
```

## Semantics

The checker tracks moves, returns, storage, and calls. Passing a linear or
affine binding to an ordinary value parameter moves it. A second use after the
move is rejected. A linear binding that reaches scope exit without being moved
is rejected; affine bindings may be dropped. Runtime representation and
destruction are separate from the static ownership check.

```sigil
record File:
  name: string

fn consume(file: File) -> None:
  print(file.name)

fn main() -> None:
  linear let file: File = File { name: 'data.txt' }
  consume(file)       # moves file into consume
  print(file.name)    # Error: use after move
```

## Status

The type checker and runtime ownership model are not implemented. The syntax is
reserved, but the binding-level model is fixed for future implementation.

## Edge Cases

- A qualifier applies to one binding: `linear let files: list[File] = ...`.
- Assignment, return, and argument passing can transfer ownership.
- `const` controls rebinding independently of ownership.
- `var` remains reserved and is not a live-binding form.
- Borrowing and explicit references are outside this first ownership model.

## See Also

- [Variables](../01-basics/002-variables.md)
- [Functions](../01-basics/007-functions.md)
- [Regions and cleanup](024-regions.md)
