# Basics

This chapter teaches the parts of Sigil needed for small command-line
programs. Sigil conventionally uses four spaces for indentation and a colon to introduce a
block. A program normally starts at `main`:

```sigil
fn main() -> None:
    print('hello from Sigil')
```

## Chapters

1. [Source layout and comments](01-layout.md) - implemented
2. [Bindings and assignment](02-bindings.md) - implemented
3. [Values and primitive types](03-values.md) - implemented
4. [Strings and interpolation](04-strings.md) - implemented
5. [Operators](05-operators.md) - implemented
6. [Control flow](06-control-flow.md) - implemented
7. [Functions and lambdas](07-functions.md) - implemented
8. [Built-in functions](08-builtins.md) - implemented
9. [Cast expressions](09-casts.md) - implemented for supported primitives

The matching runnable programs are numbered `01` through `08` in
[`docs/examples/01-basics/`](../../examples/01-basics/).
