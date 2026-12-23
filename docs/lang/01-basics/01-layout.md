# Source Layout and Comments

**Status: implemented.** See [SEP-001](../../proposals/001-comments-and-layout.md).

Sigil source files use the `.sl` extension. Newlines and indentation define
blocks; there are no braces or `end` keywords. A colon starts a block and the
following statements must be indented consistently.

Comments begin with `#` and continue to the end of the line. Blank lines are
allowed between statements. Keep the entry point explicit:

```sigil
# A comment can document the program or a statement.
fn main() -> None:
    # Four spaces introduce the function body.
    print('layout matters')
```

A statement ends at the end of its line. To continue it on the next line, put it
in brackets: inside `(`, `[` and `{` you can break a line anywhere, and its
indentation does not matter:

```sigil
fn main() -> None:
    let sizes = [
        1, 2,
        3,
    ]
    let total = (
        sizes.get(0)
        + sizes.get(1)
        + sizes.get(2)
    )
    print(total)
```

This prints `6`.

See [`01-comments-and-layout.sl`](../../examples/01-basics/01-comments-and-layout.sl).

## Common mistakes

- Use four spaces consistently inside a block.
- Put the colon on the declaration that owns the block.
- Do not use braces to replace indentation.
- A `#` inside a quoted string is data, not a comment.
- Do not indent a line deeper than the statement above it, unless that statement
  ends with `:`. The deeper line is an error (`E0389`).
- Write one statement per line. There is no `;`, and `let x = 1 print(x)` is an
  error (`E0388`).

[Basics](README.md) | Next: [Bindings](02-bindings.md)

Designed in: [SEP-001: Comments and Layout](../../proposals/001-comments-and-layout.md).
