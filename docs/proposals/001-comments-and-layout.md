---
sep: 001
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-11
superseded-by:
---
# Comments and Layout

> **Status:** implemented

## Overview

Sigil uses line comments and significant indentation. A comment starts with
`#` outside a string and continues to the end of the physical line. Blocks are
introduced by `:` and delimited by indentation; braces are not needed.

## Syntax

```text
comment       = '#', { character }, newline
block         = header, ':', newline, indent, { statement, newline }, dedent
```

Indentation uses spaces. A block must have greater indentation than its
header, and a later line must return to an indentation level already in use.

```sigil
# comment
if ready:
  print('ready')
```

## Semantics

The lexer skips comment text and emits `NEWLINE` for content, blank, and
comment-only lines. It emits `INDENT` when the leading space count increases
and `DEDENT` when it decreases. The parser consumes these layout tokens, so
they do not appear as normal AST nodes.

Indentation is counted by spaces, not visual columns. Layout is independent of
the number of spaces chosen for an outer block, provided all sibling lines use
the same count.

A line holds one statement. Any text after the end of a statement on its line
is an error (`E0388`), `;` included. A statement that ends with an indented
block, such as a `match` or a lambda with a block body, ends where the block
does.

## Examples

```sigil
if ready:
    print('ready')
    # comments may follow statements
print('done')

# Blank lines and comment-only lines do not create statements.
```

## Edge cases

- Tabs anywhere on a source line are lexer errors.
- An unindent that does not match an earlier indentation level is an error.
- `#` inside a single-quoted string is string content, not a comment marker.
- A comment-only line does not open or close a block.
- A string cannot continue across a physical newline.

## See also

- [Control flow](006-control-flow.md) for block headers and loop bodies.
- [Functions](007-functions.md) for block bodies.
- [Strings](005-strings.md) for comment markers inside strings.
