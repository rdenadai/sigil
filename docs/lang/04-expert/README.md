# Expert

These features change how a program runs: when values are computed, who answers a
request, and what happens while a program waits. Each page stands on its own.

To see when a lazy pipeline does its work, start with
[iterators](07-iterators.md#see-when-a-pipeline-runs). To give a function its input
without a terminal, start with
[effects](01-effects.md#provide-input-with-a-handler).

## Chapters

1. [Algebraic effects](01-effects.md) - implemented
2. [Async and await](02-async.md) - implemented (Linux)
3. [Iterators and lazy pipelines](07-iterators.md) - implemented
4. [Generators and yield](08-generators.md) - implemented
5. [C foreign functions](09-c-ffi.md) - implemented
6. [Child processes](10-processes.md) - implemented (Linux)
7. [Shared memory](11-shared-memory.md) - implemented (Linux)
8. [Pure functions](12-pure-functions.md) - implemented
9. [Linear and affine variables](13-linear-and-affine.md) - implemented
10. [Contracts](14-contracts.md) - implemented
11. [Refinement types](15-refinement-types.md) - implemented
12. [Workers](16-workers.md) - implemented (Linux)
13. [Static verification](17-static-verification.md) - implemented
14. [Compile-time values](18-comptime.md) - implemented (Linux and macOS)
15. [Memory safety](19-memory-safety.md) - implemented
16. [Planned features](planned.md) - reserved: regions, hot reload, and macros

The programs are in [`docs/examples/04-expert/`](../../examples/04-expert/).
