---
sep: 035
status: implemented
proposed: 2026-09-22
approved: 2026-12-18
implemented: 2026-12-18
superseded-by:
categories: [toolchain]
depends-on: [001]
related: [036, 039]
---
# Built-in Formatter

> **Status:** implemented

**Guide:** [Formatting Source Code](../lang/tools/formatting.md).

## Motivation

Sigil should have one deterministic source format. A built-in formatter removes
style-only review noise and gives editor integrations a canonical result without
requiring a configuration ecosystem.

## Syntax

The formatter adds a subcommand of the `sigil` command, not language syntax.

```text
sigil fmt [paths...]
sigil fmt --check [paths...]
sigil fmt --diff [paths...]
sigil fmt --stdin [--format=text|json]
```

`--check`, `--diff`, and `--stdin` exclude each other. Without paths, `sigil
fmt` formats the current directory. `sigilc` gets no formatter flag: its flags
stay frozen as the editor contract.

## Semantics

The formatter works on lines and tokens. The lexer's INDENT and DEDENT tokens
carry the block structure. The lines of a bracket have no such tokens: they keep
their relative depth, one level for each deeper indentation in the source, and
never start left of their statement. A comment is the text between a line's last token and the end of
the line, or a whole comment-only line. There is no lossless syntax tree.

Each file is lexed and parsed first. A file with lexer or parser errors is
never modified. The formatter applies these rules:

- Four spaces per indentation level.
- One space around binary operators: comparisons, `->`, `=>`, `:=`, `|>`,
  `??`, `?` and its ternary `:`, `/`, `//`, `%`, `&`, `|`, `^`, `<<`, `>>`,
  and every compound assignment. `+`, `-`, `*`, and `**` are binary after an
  operand and prefix otherwise, so `a - b` but `f(-1)` and `return -x`.
- `=` is spaced outside brackets. Inside brackets it keeps its style, so
  `f(name=1)` and `fn f(x: int32 = 1)` both stay as written.
- One space after `,` and `:`, and no space before them. No space after `(`,
  `[`, `.`, `?.`, or a prefix operator, and none before `)`, `]`, `.`, `?.`.
  No space between a name and the `(` or `[` that follows it: `print(x)`.
- Every other gap keeps the source's choice between one space and none. Runs
  of spaces become one space. Ranges such as `0..=3` therefore keep their
  style.
- A trailing comment sits two spaces after the code. Comment text is kept as
  written.
- A comment-only line takes the indentation of the deepest open block, or of
  the next code line, that starts at or before the comment's column.
- At most two blank lines before a top-level line and at most one inside a
  block. Blank lines at the start and end of the file are removed.
- String literals and string templates are copied byte for byte.
- Trailing whitespace is removed. Lines end with `\n`, and a non-empty file
  ends with one newline.

The formatter does not wrap long lines, does not add or remove trailing
commas, and does not sort imports: import order is module initialization
order.

The result is lexed again and compared with the input. The token streams must
be identical, apart from indentation widths and the NEWLINE tokens of blank
lines, and so must the comments. If a removed space would join two tokens
into one, such as `- -x` into `--x`, that line keeps its original spacing. If
the result still differs, the formatter reports an internal error and writes
nothing. Formatting is idempotent.

`--check` prints `would reformat <path>` for each file that would change and
exits 1 if any would. `--diff` prints a unified diff and exits 1 if any file
would change. Neither writes. Without either flag, changed files are written
in place and the command exits 0. A changed file is written to a temporary
file in the same folder, synced, given the original file mode, and renamed
over the original, so a failed write leaves the original intact. A file
without write permission, or a write that fails, is reported as `Error:
cannot write '<path>': ...`; the other files are still formatted and the
command exits 1. A file that cannot be read or parsed is
reported on stderr in the compiler's text format, the other files are still
formatted, and the command exits 1. Misused options exit 2.

Folders are searched with the shared discovery helper (SEP-039): every `*.sl`
file, skipping hidden folders and symlinks. An explicit path must be a `.sl`
regular file or a folder, and is refused when it is itself a symlink. Only
the final component is checked, as `sigilc` and `sigil test` do: a path
through a symlinked parent folder, such as a project under a symlinked home
or macOS's `/tmp`, is formatted.

`--stdin` reads standard input and writes the formatted source to standard
output. It does not read or write any file. Input must be UTF-8 and at most
the compiler's source size limit (10 MiB). On any error it exits 1 and writes
nothing to stdout; with `--format=json` it writes the `sigilc.diagnostics/1`
envelope for file `<stdin>` to stdout instead, so a client tells the two
results apart by the exit status. Invalid UTF-8 and oversize input are
`lexer` diagnostics. The envelope has no formatter stage, so a formatter
internal error is a `parser` diagnostic. `--format=json` needs `--stdin`.

Formatting opt-out regions use the existing comment syntax:

```sigil
# sigil-fmt: off
let unusual   =   [1,  2]
# sigil-fmt: on
```

The markers must be comment-only lines. Lines between them keep their text,
spacing, and blank lines. They are re-indented to the canonical depth, because
the surrounding block's indentation changes too. A region without `on` runs to
the end of the file.

`src.formatter.format_source(source, filename)` is the reusable entry point
for a future LSP `textDocument/formatting` handler.

## Examples

```text
sigil fmt --check src/
sigil fmt --diff file.sl
cat file.sl | sigil fmt --stdin
```

## Edge cases

- Parse errors leave files unchanged.
- Source that nests too deeply for the parser, such as thousands of nested
  parentheses, is reported as a parse error and left unchanged.
- `--stdin` does not read or write project files.
- An opted-out region keeps its source text except for its indentation.
- Windows line endings become `\n`.
- `assert` failure messages quote the source text, so a
  reformatted condition is quoted with the new spacing.
- The safety check compares comments by text and order, not by the line or
  level they sit on. A comment-only line can move to another indentation
  level, which matters for a comment that applies to the next line, such as the
  suppression comments of [SEP-036](036-linter.md).

## Alternatives considered

- User-configurable formatting rules. Rejected; one stable style is the goal.
- A lossless syntax tree with attached comments. Rejected for v1: the tokens
  already carry the structure, and the token comparison makes the line-based approach safe.
- Line wrapping at 100 columns and trailing commas in multi-line collections.
  Dropped for v1. When it was decided the grammar had no multi-line expressions;
  now lines inside brackets can break ([SEP-001](001-comments-and-layout.md)), so
  a later version can add wrapping.
- Sorting imports. Rejected: import order is module initialization order.

## Resolved questions

None. Comments are recovered from the source text instead of the AST, and
folders use the shared discovery helper instead of module discovery.

## Status

Implemented in `src/formatter/` with the `sigil fmt` subcommand. Every parsing
program in `docs/examples/` keeps its tokens and formats idempotently. Two of
them would change, only in the spacing before a trailing comment that was
aligned with extra spaces; they are left for a separate change.

## See also

- [Comments and Layout](001-comments-and-layout.md)
- [Modules and Imports](013-modules.md)
- [Package Manager and Single-File Scripts](039-package-manager.md)
- [Formatting guide](../lang/tools/formatting.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked formatting rules to source layout and related command-line tools.

### Update — 2026-12-30

- Renamed the section of settled questions.

### Update — 2027-01-01

- Removed the mention of `assert_eq`, which
  [SEP-122](122-unified-test-api.md) removed.
