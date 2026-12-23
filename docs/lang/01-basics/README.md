# Basics

This chapter has what a small command-line program needs. Read it in order, or
start with [Getting started](../getting-started.md) if nothing is installed yet.

A program starts at `main`:

```sigil
fn main() -> None:
    print('hello from Sigil')
```

`main` can also return an `int32`, which becomes the exit status, as in
[`17-managed-fields-and-main-status.sl`](../../examples/02-intermediate/17-managed-fields-and-main-status.sl).
A program that uses files or pipelines returns `Result[None, IoError]` or
`Result[None, PipelineError]`: when that [`Result`](../03-advanced/03-result.md)
holds an error, the program prints it and exits with status 1.

## Chapters

1. [Source layout and comments](01-layout.md) - implemented
2. [Bindings and assignment](02-bindings.md) - implemented
3. [Values and primitive types](03-values.md) - implemented
4. [Strings and interpolation](04-strings.md) - implemented
5. [Operators](05-operators.md) - implemented
6. [Control flow](06-control-flow.md) - implemented
7. [Functions and lambdas](07-functions.md) - implemented
8. [Built-in functions](08-builtins.md) - implemented
9. [Cast expressions](09-casts.md) - implemented

The programs are in [`docs/examples/01-basics/`](../../examples/01-basics/).
