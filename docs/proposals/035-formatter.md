---
sep: 035
status: proposed
proposed: 2026-09-22
approved:
implemented:
superseded-by:
---
# Built-in Formatter

> **Status:** proposed

## Motivation

Sigil should have one deterministic source format. A built-in formatter removes
style-only review noise and gives editor integrations a canonical result without
requiring a configuration ecosystem.

## Syntax

The formatter adds CLI commands, not language syntax. The current executable
is named `sigilc`; the public `sigil fmt` spelling requires a wrapper or CLI
rename and must be decided with the package-manager work.

```text
sigil fmt [path]
sigil fmt --check [path]
sigil fmt --diff [path]
sigil fmt --stdin
```

The existing indentation-based syntax remains authoritative. Formatting must
never rewrite tokens in a way that changes parsing or semantics.

## Semantics

The formatter parses each file and formats a lossless source representation
while preserving comments and string contents. The current lexer discards
comments, so comment preservation requires a token/source layer before AST
formatting can be accepted. It writes the result only after successful
parsing. It uses:

- four spaces per indentation level and no tabs;
- one blank line between top-level items, with no trailing whitespace;
- spaces around operators and after commas;
- stable wrapping at a 100-character soft limit;
- sorted imports within their existing import groups;
- preserved trailing commas in multiline collections.

`--check` exits nonzero when a file differs. `--diff` prints a unified diff.
`--stdin` writes formatted source to stdout and does not touch the filesystem.
Files containing parse errors are not modified and return the compiler's normal
diagnostic format.

Formatting opt-out regions use the existing comment syntax:

```sigil
# sigil-fmt: off
let unusual   =   [1,  2]
# sigil-fmt: on
```

## Examples

```text
sigilc fmt --check src/
sigilc fmt --diff file.sl
cat file.sl | sigilc fmt --stdin
```

`sigil` may become the installed public name later; the proposal does not make
that rename implicitly.

## Edge cases

- Parse errors must leave files unchanged.
- `--stdin` must not read or write project files.
- Formatting an opted-out region must preserve its source bytes, including
  comments that the formatter cannot parse into the AST.

## Alternatives considered

- User-configurable formatting rules. Rejected for the initial formatter; one
  stable style is the goal.
- Token-only formatting. Rejected because indentation, nesting, and alignment
  require the parsed structure.

## Open questions

- Whether comment attachment should be represented in the parser AST or a
  formatter-specific lossless tree.
- Whether formatting a directory should follow module discovery rules from
  SEP 013 or use filesystem recursion.

## Status

The formatter is proposed. The first implementation should add lossless comment
handling, use the existing parser, and expose a reusable formatting function
for future LSP `textDocument/formatting` support.

## See also

- [Comments and Layout](001-comments-and-layout.md)
- [Modules and Imports](013-modules.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
