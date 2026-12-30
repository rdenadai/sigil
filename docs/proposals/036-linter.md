---
sep: 036
status: implemented
proposed: 2026-09-22
approved: 2026-12-18
implemented: 2026-12-18
superseded-by:
categories: [toolchain]
depends-on: []
related: [034, 035, 046, 124]
---
# Built-in Linter

> **Status:** implemented

**Guide:** [Linting Source Code](../lang/tools/linting.md).

## Motivation

The compiler catches invalid programs, but many maintainability issues are
valid programs that deserve feedback. A built-in linter can reuse parsed and
analyzed information and provide consistent diagnostics without a plugin system
in the first release.

## Syntax

The linter is the `lint` subcommand of the `sigil` command:

```text
sigil lint [paths...]
sigil lint --fix [paths...]
sigil lint --format=json [paths...]
```

With no path it lints the current folder. A folder means every `*.sl` file
below it, found by the same helper as `sigil test`: hidden folders and
symlinks are skipped. A file argument must be a `.sl` file.

Rule levels live in the `[lint]` table of `sigil.toml`, the project file found
by walking up from each linted file:

```toml
[lint]
allow = ["shadowed-variable"]
deny = ["unused-import"]
```

`allow`, `warn`, and `deny` are lists of rule names. A rule not listed is a
warning.

A suppression comment allows rules for one line:

```sigil
# sigil-lint: allow(unused-variable)
let temporary = compute()
let other = compute()  # sigil-lint: allow(unused-variable, shadowed-variable)
```

## Semantics

### Pipeline

Each file is lexed, parsed, and analyzed once, exactly as `sigil check` does,
including its imports. A file with compiler errors is not linted: `sigil lint`
reports its compiler errors under a `<file>: not linted; it does not compile`
line and exits 1. `--fix` never changes such a file.

The rules then walk a second parse of the same tokens, so they see the program
as written rather than the tree the analyzer rewrites. The rules prefer missing
a finding to reporting a false one.

### Rules

Rule codes use ranges: `L00xx` dead or unused code, `L01xx` style, `L02xx`
effects, `L03xx` regions (reserved), `L04xx`
performance, and `L05xx` safety. The kebab-case name is the identifier in `sigil.toml` and in
suppression comments; the `L` code is the diagnostic code.

| Code | Rule | Default | Fixable |
|---|---|---|---|
| `L0001` | `unused-variable` | warning | no |
| `L0002` | `unused-import` | warning | partly |
| `L0003` | `unreachable-code` | warning | no |
| `L0004` | `shadowed-variable` | warning | no |
| `L0005` | `duplicate-match-arm` | warning | no |
| `L0006` | `unused-alias` | warning | no |
| `L0201` | `pure-candidate` | allowed | no |
| `L0401` | `comptime-candidate` | warning | yes |
| `L0501` | `sql-template` | warning | no |
| `L0502` | `reference-cycle` | warning | no |
| `L0503` | `unconditional-recursion` | warning | no |
| `L0504` | `print-in-server` | warning | no |

Common to the name rules: a name that starts with `_`, including `_` itself,
is never reported. Function, method, lambda, and effect handler parameters are
not checked, and neither are names declared with `export` or re-exported with
`export name`.

- **`unused-variable` (L0001).** A binding that nothing reads. Bindings are
  `let` and `const` declarations, the names of a destructuring declaration,
  `for` loop variables, the names a `match` arm or `catch` pattern binds, and
  `catch ... as name`. A read is any use of the name where the binding is in
  scope, including inside a nested function or lambda and in a string
  template. Assigning the variable with `:=` or `=` is not a read, so a
  variable that is only written is reported. A compound assignment such as
  `+=` and a destructuring assignment count as reads. Module-level
  declarations are covered too, unless they are exported.
- **`unused-import` (L0002).** A name an import binds that the module never
  reads: the name or alias of a `from x import a as b`, the alias of
  `import x as m`, or the first segment of `import a.b`. A name used only as
  a type, base class, decorator, effect, or numeric literal suffix is read. A
  member name never reads an import: `util.triple(1)` reads `util`, not an
  imported `triple`. Several `import a.x` statements share the root `a`, so
  one use of `a` reads them all.
- **`unreachable-code` (L0003).** The first statement after a `return`,
  `break`, or `continue` in the same block. The finding underlines that
  statement's first line; later statements of the block are not reported
  again. Code after a statement that always returns, such as an `if` whose
  every branch returns, is not reported.
- **`shadowed-variable` (L0004).** A binding (the kinds listed under
  `unused-variable`) whose name is already bound in an enclosing scope of the
  same function or of an enclosing function, by a binding or a parameter.
  Module-level names are not considered, so a local may reuse the name of a
  global, a function, or an import. Sibling scopes, such as two `for` loops
  that both use `i`, do not shadow each other. Parameters of nested functions
  and lambdas are not reported.
- **`duplicate-match-arm` (L0005).** A `match` arm whose pattern, or each
  alternative of its `or` pattern, is equal to an alternative of an earlier
  arm that has no guard. Patterns compare by structure: binding names do not
  matter, a bound name and `_` are equal, and `p as name` equals `p`. A
  guarded arm never makes a later arm a duplicate, but a guarded arm can be a
  duplicate. The compiler already rejects arms after an irrefutable pattern
  and arms a union match has already covered.
- **`unused-alias` (L0006).** A type alias
  ([SEP-048](048-refinement-types.md#type-aliases)) that no other type and no expression of the
  module names, unless it is exported.
- **`pure-candidate` (L0201).** A function or method with no effect of any kind
  that is not declared `pure` ([SEP-046](046-pure-functions.md)). `main`,
  constructors, decorated and abstract functions, and local functions are not
  reported, nor is a generic function whose bound does not promise a pure method.
  The answer comes from the analyzer and not from the parsed tree. The rule is
  off unless `[lint]` lists it, because most programs have many such functions.
- **`comptime-candidate` (L0401).** A call that an optimized build would evaluate
  ([SEP-051](051-compile-time-execution.md#automatic-evaluation)), in the
  initializer of a module `const` or in the body of a loop. The rule runs no code,
  so the evaluation that it suggests can still fail.
- **`sql-template` (L0501).** A string template with a value in it as the `sql` argument of a
  method of [`std.data.sqlite`](078-sqlite.md). A template that a variable carries to the call is not
  reported.
- **`reference-cycle` (L0502).** The second of two writes in one function that make two objects
  refer to each other: a field of `a`, or a `list`, `set` or `map` in one, gets `b`, and one of `b`
  gets `a`. An object that gets itself is reported too. `a` and `b` are variables or `self`. Nothing
  is reported when the writes are in different branches, when a variable got another object between
  them, or when the function gives the field another value later. See
  [SEP-092](092-weak-references.md#finding-cycles).
- **`unconditional-recursion` (L0503).** Every modeled path in a synchronous
  module function reaches a direct self call before it can return.
  See [SEP-124](124-automatic-tail-recursion-elimination.md#diagnostics).

- **`print-in-server` (L0504).** The first `print` of a module that calls `net.listen`, `http.serve`,
  `http.serve_on` or `http_sync.serve`. Into a pipe or a file the text waits in a buffer;
  [`std.system.log`](083-logging.md) writes each line at once. A `print` in another module is not reported.

### Levels and exit status

`allow` drops a rule's findings. `warn` reports them as warnings. `deny`
reports them as errors. `sigil lint` exits 0 when it reports only warnings and
1 when it reports an error: a denied finding, a compiler error, a `[lint]`
configuration error, a path it cannot read, or an internal error. The exit
status is the same with `--format=json`. An internal error, such as a compiler
bug, prints `internal error while linting '<file>'` on stderr and the run goes
on with the next file.

A rule name that `[lint]` does not know, a key other than `allow`, `warn`, or
`deny`, a value that is not a list of strings, and a rule listed at two levels
are configuration errors. They point at the offending text in `sigil.toml`
with code `lint-config`, whether the settings are a `[lint]` table, an inline
`lint = { ... }`, dotted `lint.deny` keys, or `[lint.deny]` subtables.

### Suppression

`# sigil-lint: allow(rule, ...)` alone on a line suppresses those rules on the
next line. After code, it suppresses them on its own line. A finding is
matched by the line where it starts. There is no region or file form, and a
suppression of an unknown rule name does nothing. Text after the closing
parenthesis is ignored, so a reason can follow.

### Output

Text output uses the compiler's diagnostic rendering on stdout:

```text
warning[L0001]: unused variable `temporary`
  --> src/main.sl:2:9
   |
 2 |     let temporary = compute()
   |         ^^^^^^^^^
```

A denied finding prints as `error[L0001]`. Errors about paths go to stderr.

`--format=json` prints one `sigilc.diagnostics/1` envelope for the whole run.
Lint findings use `stage: "lint"`, the `L` code in `code`, and an additional
`rule` key with the rule name. Compiler errors keep their usual stage and
shape. The envelope `file` is the path argument when there is one, and null
when there are several; each diagnostic names its own `file`.

Lint findings never appear in `sigil check` or `sigilc --check`. An editor
that wants them runs `sigil lint --format=json <file>`.

### Fixes

`--fix` writes `comptime` before the calls of `comptime-candidate`, with
parentheses where the call goes on, as in `(comptime f(2)).member`. It also removes
the unused names of a
`from x import a, b` that keeps at least one used name. It never removes a
whole import, because import order is module initialization order. The fix
deletes only each removed name, its `as` alias, and one separator; every other
byte of the file stays the same. Before writing, it parses the result, checks
that each `from` import lists exactly the names it kept, and analyzes it again;
if the fixed file would not compile, the file is not changed. The new text
goes to a temporary file in the same folder, which is synced, given the
original file mode, and renamed over the file. A read-only file is not
changed. Fixed findings are not reported; the others are.

## Examples

```text
$ sigil lint src/
warning[L0002]: unused import `triple`
  --> src/main.sl:1:26
   |
 1 | from util import double, triple
   |                          ^^^^^^
$ sigil lint --fix src/
$ head -1 src/main.sl
from util import double
```

## Edge cases

- A file with parser or semantic errors is never linted or fixed.
- A suppression comment applies to one line only.
- Linting a module file on its own fails when its `module` declaration needs
  a module root above its folder and no `sigil.toml` sets that root, exactly as
  `sigil check` does on that file.
- An import used only for its module initialization is reported as unused,
  since nothing reads it; suppress the finding to keep it.
- `--fix` replaces the file with a new one, as `sigil fmt` does. The new file
  keeps the mode but belongs to the user who runs the command, and a hard link
  to the old file keeps the old text.

## Alternatives considered

- Start with a user-loadable plugin API. Deferred; the built-in rule contract
  should stabilize before exposing compiler internals to plugins.
- Run lint before type checking. Rejected because lint must not report on a
  program the compiler rejects.
- A `--strict` flag that promotes every warning. Replaced by `deny` in
  `sigil.toml`, which is per rule and lives with the project.
- A separate lint configuration file. Rejected in favor of one `sigil.toml`.
- One envelope per file in JSON output. Rejected: clients read a single JSON
  object.
- Report `unreachable-pattern` in general. Narrowed to `duplicate-match-arm`,
  since the compiler rejects the other unreachable arms.

## Resolved questions

- Lint configuration is the `[lint]` table of `sigil.toml`.
- Rule codes map to ranges by category, listed under Rules.

## Future work

- An `info` severity and a `todo-comment` rule.
- A fix for `unused-variable` that prefixes the name with `_`.
- `unreachable-code` after statements that always return.
- Rules in the style, effects, and performance ranges.

## Status

Implemented in `src/linter/`: the five rules, `[lint]` levels, suppression
comments, text and JSON output, and the `unused-import` fix. Tests live in
`tests/linter/`.

## See also

- [Linting Source Code](../lang/tools/linting.md)
- [Structured Type Diagnostics](034-structured-diagnostics.md)
- [Modules and Imports](013-modules.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Connected lint diagnostics to the formatter, structured errors and purity analysis.

### Update — 2026-12-29

- Added `unconditional-recursion` to warn about missing base cases independently
  of stack use under [SEP-124](124-automatic-tail-recursion-elimination.md).

### Update — 2026-12-30

- Renamed the section of settled questions.
- Added `print-in-server`, since a server that reports with `print` can show nothing under a pipe (#792).
