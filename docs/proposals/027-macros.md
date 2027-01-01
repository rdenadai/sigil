---
sep: 027
status: proposed
proposed: 2026-09-11
approved:
implemented:
superseded-by:
categories: [metaprogramming]
depends-on: [013]
related: [014, 051]
---
# Hygienic Macros

> **Status:** proposed. Design only; nothing is implemented. The keywords
> `macro`, `quote`, and `unquote` are reserved.

## Overview

A macro is a template for code. The compiler replaces each use of the macro
with the template, filled in with the code the caller wrote, before it checks
types. A function receives **values**; a macro receives **code**.

```sigil
macro fn unless(condition, body):
    if not $condition:
        $body

fn main() -> None:
    let n = 0
    unless n > 0:
        print('not positive')
```

The compiler sees this program:

```sigil
fn main() -> None:
    let n = 0
    if not (n > 0):
        print('not positive')
```

Nothing remains at run time: no call, no closure, no cost.

## Motivation

Most code that repeats belongs in a function. Three things cannot go there.

**1. A block of the caller's code.** A Sigil lambda is one expression, so a
function cannot receive a block. A macro can, and `return`, `break`, `try`,
and `await` in the block still act on the caller's function:

```sigil
macro fn repeat(times, body):
    for _ in 0..$times:
        $body

fn first_error(jobs: list[Job]) -> Option[string]:
    repeat 3:
        for job in jobs:
            if job.failed():
                return job.name        # returns from first_error
    return None
```

**2. An argument that may not run.** A function evaluates its arguments first.
A macro decides whether and when they run:

```sigil
macro fn log_debug(message):
    if DEBUG:
        print($message)

log_debug!(`state: {expensive_dump()}`)   # no dump when DEBUG is false
```

**3. The text of an argument.** Only the compiler knows what the caller wrote:

```sigil
macro fn show(value):
    let result = $value
    print(`{source($value)} = {result}`)

show!(width * 2)                          # prints: width * 2 = 84
```

### What to use instead

A macro is the last choice, because the reader must know the template to
understand the call.

| Need | Use |
|---|---|
| Reuse a computation | a function |
| Wrap a function with logging, timing, or a retry | a decorator ([SEP-014](014-decorators.md)) |
| Work with many types | generics ([SEP-021](021-generics.md)) |
| Compute a value while compiling | `comptime` ([SEP-051](051-compile-time-execution.md)) |
| Pass a block, skip an argument, or print its source | a macro |

## Syntax

```ebnf
macro_declaration = "macro", function_keyword, identifier,
                    lparen, [ identifier, { comma, identifier } ], rparen,
                    colon, block;
macro_block_use = identifier, [ expression, { comma, expression } ], colon, block;
macro_call_use = identifier, "!", lparen, [ expression, { comma, expression } ], rparen;
macro_splice = "$", identifier;
```

The body of a macro is the template. `$name` marks the place where the
caller's code goes, and is valid only inside a macro.

A macro is used in one of two forms:

- **Block form**, a statement: `unless n > 0:` with an indented block. The
  block fills the last parameter. The shape, a name followed by an expression
  and a colon, has no other meaning in Sigil, so it needs no mark.
- **Call form**, with `!`: `show!(width * 2)`. The mark warns the reader that
  this is not a function: an argument may run twice, later, or never.

The call form is an expression when the template is a single expression, and a
statement otherwise.

A macro is declared at module level, before or after its uses. Parameters have
no types; the types are checked after expansion.

## Semantics

### Hygiene

Names in the template and names in the caller's code never mix. This is what
"hygienic" means:

```sigil
macro fn show(value):
    let result = $value
    print(`{source($value)} = {result}`)

let result = 10
show!(result + 1)                         # prints: result + 1 = 11
```

The template's `result` and the caller's `result` are two variables. A
template without hygiene, as in C, would read its own `result` before it has a
value. The rules are:

- A name that the template declares is new in each expansion. The caller
  cannot see it.
- Any other name in the template, such as a function it calls, means what it
  means where the macro is **declared**, also when the macro is imported and
  the name is private to its module.
- A name in the caller's code means what it means at the **call**.

A template cannot declare a name for the caller, except one that the caller
passes: `let $name = ...`.

### Splices are code, not text

`$condition` inserts a syntax tree. An operator in the argument cannot change
the meaning of the template: with `macro fn double(x): $x * 2`, `double!(1 + 2)`
is `(1 + 2) * 2`.

Each `$name` inserts the code again, so an argument used twice runs twice. Bind
it with `let` to run it once. The compiler warns when an expression parameter
appears more than once in a template and the argument has effects.

`source($name)` is the caller's text of an argument, as a `string`.

### Expansion

Expansion runs after parsing and before type checking. The outermost macro
expands first, then the macros in the result. A macro may use other macros and
itself; expansion stops with an error after 64 nested levels or 100,000 nodes.

A macro only fills in its template. It cannot run code, read files, or inspect
types while compiling. Expansion always ends and always gives the same result.

### Types, effects, and errors

The expanded code follows every normal rule: types, effects, `Blocking`,
ownership. A macro can hide a check from the reader, but never from the
compiler.

An error in expanded code shows the call first, then the template:

```text
error[E0300]: Cannot use 'string' as a condition
  --> main.sl:4:12
   |
 4 |     unless name:
   |            ^^^^
   = note: in the expansion of 'unless', guards.sl:2:12
```

### Modules

`export macro fn` exports a macro, and `from guards import unless` imports it,
as for a function. A macro is not a value: it cannot be passed, stored, or
decorated.

### Tools

- `sigil expand file.sl` prints the program after expansion.
- The formatter formats templates and calls, not expansions.
- The linter does not report findings in expanded template code.
- The editor's go-to-definition opens the template.

## What macros cost

- **Readers** meet constructs that are not in the language. A project with many
  macros becomes a dialect that newcomers must learn first.
- **The compiler** needs a stage between the parser and the analyzer, two
  positions for each error, and scopes that follow declarations instead of
  text. Each new syntax feature must also work inside templates.
- **Tools** need the imported modules to understand a file that uses macros.

The limits in this proposal (templates only, `!` on calls, no access to types)
keep these costs small. They can be relaxed later, but not taken back.

## Dependencies

- [SEP-013](013-modules.md): import and export.
- [SEP-034](034-structured-diagnostics.md): notes with a second position.

It needs no other proposed SEP. [SEP-051](051-compile-time-execution.md)
produces values and this SEP produces syntax; neither uses the other.

## Phasing

1. **MVP:** block and call forms in one module, hygiene, `source`, limits,
   errors with both positions, `sigil expand`.
2. Imported macros.
3. Formatter, linter, and editor support for templates.

## Alternatives considered

- **No macros.** Decorators, generics, and `comptime` cover most needs, and Go
  and Python do well without macros. The three cases under Motivation stay
  unsolved. This is a sound choice if they turn out to be rare in Sigil code.
- **Blocks as arguments** (`repeat(3): ...` passes a closure, as in Kotlin and
  Ruby). It solves only the first case, with a run-time cost, and `return` in
  the block needs special rules. It would need no macros and deserves its own
  SEP if the first case is the only one wanted.
- **Macros that run code** (procedural macros in Rust, Lisp macros). They can
  generate code from types or files. Rejected: slow builds, builds that depend
  on the machine, and code that readers cannot predict. `quote` and `unquote`
  stay reserved for this.
- **`return quote:` around the template**, as in the first draft. Rejected: a
  macro only has a template, so the words add nothing.
- **Calls without `!`.** Rejected: `show(x)` looks like a function that
  evaluates `x` once.
- **Text substitution**, as in C. Rejected: it breaks names and precedence.

## Open questions

- Is the block form common enough to justify macros, or should blocks as
  arguments be tried first?
- Should a macro be able to produce declarations, such as a record and its
  functions?
- Should the standard library export macros, for example `show!`?

## Status

Proposed, and on hold (2026-12-23). SEP-046 to SEP-051 come first. If a
simpler form covers the cases under Motivation, such as blocks as arguments, a
new SEP will propose it and this one will be closed. The lexer and grammar reserve the keywords and the declaration,
quote, splice, and use forms. No compiler stage implements them.

## See also

- [Decorators](014-decorators.md)
- [Compile-Time Execution](051-compile-time-execution.md)
- [Functions](007-functions.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked macros to modules and neighboring metaprogramming proposals. The design
  remains under review.
