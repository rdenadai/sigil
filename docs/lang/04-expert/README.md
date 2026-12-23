# Expert

Start with [lazy pipelines](07-iterators.md#see-when-a-pipeline-runs) to see
when your code processes each item, or run a
[synchronous effect handler](01-effects.md#provide-input-with-a-handler) to
supply an input without using the terminal. The reserved chapters describe
designs that cannot be run yet.

## Chapters

1. [Algebraic effects](01-effects.md) - implemented
2. [Async and await](02-async.md) - implemented (Linux)
3. [Regions and cleanup](03-regions.md) - reserved
4. [Linear and affine values](04-linearity.md) - reserved
5. [Hot reload](05-hot-reload.md) - reserved
6. [Macros](06-macros.md) - proposed
7. [Iterators and lazy pipelines](07-iterators.md) - implemented
8. [Generators and yield](08-generators.md) - implemented
9. [C foreign functions](09-c-ffi.md) - implemented
10. [Child processes](10-processes.md) - partial (Linux; no shared memory yet)
11. [Pure functions](11-pure-functions.md) - implemented

Runnable and reserved examples are in
[`docs/examples/04-expert/`](../../examples/04-expert/). Read each page's
status banner before using its syntax. Only examples marked passing are part
of the runnable learning path.
