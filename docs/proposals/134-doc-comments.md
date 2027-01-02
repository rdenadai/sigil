---
sep: 134
status: accepted
proposed: 2027-01-02
approved: 2027-01-02
implemented:
superseded-by:
categories: [fundamentals, toolchain]
depends-on: [099]
related: [036, 132, 133]
---

# Documentation Comments

> **Status:** accepted on 2027-01-02, not implemented.

## Motivation

A library author explains a function beside it, and the compiler drops the
text: `#` comments say nothing about whether they are notes or
documentation. Tools such as the offline reference of SEP-132 need prose that
the author published on purpose, for every kind of declaration, including
those without a body.

## Proposed interfaces

A line whose first characters are `##` followed by a space, or `##` alone,
is a documentation comment. It documents the declaration that follows it. A
line that starts with `##!` documents the module.

| Documented | Where the lines go |
| --- | --- |
| Module | `##!` lines before the first statement of the file |
| Function, method, `test`, `extern` | Before it and before its decorators |
| Class, record, enum, protocol, type alias | Before it and before its decorators |
| Field, enum variant, protocol or abstract requirement | Before the member |
| Module constant and module `let` | Before it |

The text is Markdown. `##` and one following space are removed, and further
indentation stays. The first paragraph is the summary. No new literal,
syntax or runtime behavior: every such line is a comment today.

Lines that start with `###` or with `##` followed by another character are
ordinary comments, so banners and commented out code keep their meaning.

### Format

The summary is one sentence on the first line. A blank documentation line and
free Markdown may follow. Then come the sections, each one a name alone on a
line with its content indented by four spaces, in this order:

| Section | Content | Applies to |
| --- | --- | --- |
| `Args:` | `name: text`, one entry per parameter, in the order of the signature | Functions and methods with parameters |
| `Returns:` | What the result means | A result other than `None` |
| `Errors:` | `Variant: text`, when each failure happens | A `Result` or `Option` result |
| `Aborts:` | When a call stops the program | Invalid operations and `requires` |
| `Effects:` | `Name: text`, why or when the call has the effect | Functions and methods with effects |
| `Example:` | A fenced `sigil` block | Any declaration |

Every section is optional. Types and defaults are never repeated, since the
signature gives them. Neither is the list of effects: the compiler knows it,
including inferred effects that no signature shows, and tools print it.
`Effects:` only explains, as in `Blocking: Reads the whole file from disk.`. A type or module uses only `Example:`, and
its members are documented where they are declared.

```sigil
fn divide(total: int32, parts: int32) -> Option[int32]:
    return parts == 0 ? None : total // parts
```

documented reads:

```sigil
## Divide a total into equal parts.
##
## Args:
##     total: The amount to divide.
##     parts: How many parts to make.
##
## Returns:
##     The size of each part, rounded down.
##
## Errors:
##     None: When `parts` is zero.
fn divide(total: int32, parts: int32) -> Option[int32]:
    return parts == 0 ? None : total // parts
```

### Linter

| Rule | Default | Reports |
| --- | --- | --- |
| `misplaced-doc-comment` | warning | A comment that documents nothing, and `##!` after the first statement |
| `doc-mismatch` | warning | An unknown or repeated section, a name in `Args:` that is not a parameter, a parameter missing from `Args:`, `Returns:` on a `None` result, and a name in `Effects:` that is not an effect of the function |
| `missing-doc` | off | An exported module, declaration or member without a comment, or whose summary is still a `TODO` |

They follow the existing levels of `[lint]` in `sigil.toml` and the
`# sigil-lint: allow(...)` comment of SEP-036.

### Adding the missing comments

`sigil lint PATH --add-docs` writes a comment above each declaration that
`missing-doc` covers. It writes what the code states and leaves `TODO` where
only the author knows the intent:

| Part | Taken from | Otherwise |
| --- | --- | --- |
| `Args:` names | The signature | Text is `TODO` |
| `Errors:` entries | The error variants that the body returns, or `None` for an `Option`, with the condition of a plain guard that returns it | `TODO` |
| `Aborts:` | Each `requires` clause, with its message, and each `assert` of the body | Section omitted |
| `Effects:` | The effects of the function, declared or inferred, with the call that brings each one | `TODO` |
| `Returns:` and the summary | Nothing: a name is not a description | `TODO` |

For the `divide` above it writes:

```sigil
## TODO: describe.
##
## Args:
##     total: TODO
##     parts: TODO
##
## Returns:
##     TODO
##
## Errors:
##     None: When `parts == 0`.
```

and for a function that calls `fs.read_text`:

```sigil
## Effects:
##     Blocking: Calls `fs.read_text`.
```

Inferred text quotes the code and never paraphrases it. The command never
changes an existing comment or any code, so a later change of the function
does not rewrite what it wrote, and running it twice adds nothing. It lists
the files it changed. A summary that starts with `TODO` still counts as
missing.

## Complete examples

```sigil
##! Geometry of simple shapes.

## A square, described by its side.
record Square:
    ## Length of one side, never negative.
    side: int32

## Return the area of a square.
##
## The result is never negative.
fn area(square: Square) -> int32:
    return square.side * square.side

fn main() -> None:
    print(area(Square { side: 3 }))
```

The program prints `9` today and under this proposal. The module documents
itself as "Geometry of simple shapes.", and `area` has the summary "Return
the area of a square."

A blank line detaches the comment, which is the failure case:

```sigil
## Return the area of a square.

fn area(side: int32) -> int32:
    return side * side

fn main() -> None:
    print(area(2))
```

The program runs, `area` has no documentation and the linter reports it.

## Semantics

Consecutive documentation lines at the indentation of the declaration form
one comment. A blank line, an ordinary comment or a change of indentation
between the comment and the declaration detaches it. Inside a function body
`##` lines document nothing and are ordinary comments.

Comments and documentation comments are not part of the program. `build` and
`run` discard their text: no string of it is allocated at run time or stored
in the binary. Only tools that ask for it, such as the linter and the catalog
builder of SEP-132, keep it, and the parser attaches it to declarations for
them. It changes no type, effect or layout. Added lines move the line numbers
that runtime messages print, as any added line does. A private declaration
may be documented, and only exported ones enter the catalog.

`sigil fmt` keeps each comment attached to its declaration, indented with it,
and does not rewrite the text.

## Error handling

Documentation never fails a build. The linter rules above report problems:

```text
warning: documentation comment documents nothing (misplaced-doc-comment)
```

## Implementation notes

Extend the native lexer and parser, and the analyzer so that the declarations
and module exports carry their text. Extend the formatter, and the linter with
the three rules and `--add-docs`, which inserts lines and writes each file
atomically.
Describe the two prefixes beside the comment rule of
[sigil.ebnf](../../src/parser/sigil.ebnf). The Python reference ignores them
as it does any comment. Write the comments of the standard library after the
compiler keeps them. No new dependency.

## Performance and memory

Keeping the text takes linear time and memory in the size of the comments.
`check`, `build` and `run` do not retain it, and must stay within 1% of their
current median time on the standard library, measured over 20 runs in normal
and optimized builds. The binary contains no documentation text.

## Alternatives considered

- **Docstrings in `'''...'''`.** Familiar from Python, but they need a new
  multiline literal and cannot describe a field, a variant or a method
  without a body.
- **Ordinary `#` comments**, as in Go. Nothing new to type, but a note or a
  `TODO` above a function would be published.
- **`///` or `/** */`.** `//` is not a comment in Sigil, whose comments start
  with `#`.

## Decisions

- Documentation is written in `##` comments before the declaration, and `##!`
  for the module.
- Sections are indented, as in Google style Python, and include `Effects:`.
- `missing-doc` is off by default, and `sigil lint --add-docs` writes the
  skeletons.
- The compiled program carries no comment or documentation text.
- Code blocks of documentation do not run as tests in the first version.

## Decisions for review

No open question. The design was approved on 2027-01-02.

## Validation

Every kind of declaration, with and without decorators, keeps its text.
Cover blank lines, ordinary comments between, `###` banners, indentation
changes, `##!` in the wrong place, Unicode, an empty comment and a file with
only a module comment. Formatting twice gives the same file. A program
behaves the same with and without its documentation, and a marker string
written in a comment is not found in its binary.
Each linter rule has a positive and a negative case. Every inferred
entry of `--add-docs` is compared with a hand written expectation, and an
unclear condition gives `TODO`. `--add-docs` keeps
behavior and formatting, changes nothing on a second run and leaves a file
with a syntax error untouched.

## Not included

A documentation site generator, links between symbols, editor integration,
reading the text from a program, writing prose automatically and running the
code blocks of documentation as tests.

## Delivery and references

Deliver lexing, attachment and the formatter cases first, then the linter
rules and `--add-docs`, then the comments of the standard library. [SEP-132](132-offline-guides.md)
is the first consumer. See [linter](036-linter.md) and
[native toolchain](099-self-hosted-toolchain.md).
