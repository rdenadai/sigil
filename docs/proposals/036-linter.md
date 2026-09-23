---
sep: 036
status: proposed
proposed: 2026-09-22
approved:
implemented:
superseded-by:
---
# Built-in Linter

> **Status:** proposed

## Motivation

The compiler catches invalid programs, but many maintainability issues are
valid programs that deserve feedback. A built-in linter can reuse parsed and
analyzed information and provide consistent diagnostics without a plugin system
in the first release.

## Syntax

The linter adds CLI commands and source comment suppressions. The current CLI
has no subcommands; implementation must add a command dispatcher (for example,
`argparse.add_subparsers`) without breaking the existing compiler invocation.

```text
sigil lint [path]
sigil lint --fix [path]
sigil lint --strict [path]
sigil lint --format=json [path]
```

Suppression comments follow the current comment syntax:

```sigil
# sigil-lint: allow(unused-variable)
let temporary = compute()
```

## Semantics

Linting runs after parsing and semantic analysis. Compiler errors prevent lint
rules from running on the affected file. The initial rule set is deliberately
small:

| Rule | Default severity | Fixable |
|---|---|---|
| `unused-variable` | warning | yes, prefix with `_` |
| `unused-import` | warning | yes |
| `unreachable-code` | warning | no |
| `unreachable-pattern` | warning | no |
| `shadowed-variable` | warning | no |
| `todo-comment` | info | no |

`--strict` promotes warnings to errors. Future rules may cover allocation,
effects, linear values, and performance, but they must not duplicate compiler
errors or require reserved language features before those features exist.

JSON diagnostics use the existing `sigilc.diagnostics/1` envelope. Lint rules
use stable `L0xxx` codes and include the rule name in the message until a
future schema adds a dedicated `rule` field. `--fix` applies only rules
explicitly marked as safe and leaves source unchanged if a parse error exists.

Comment suppressions require source comments to remain available to the linter;
the current lexer skips them. The implementation therefore needs source-level
comment scanning or a lossless token layer.

## Examples

```text
sigilc lint --strict src/
warning[L0001]: unused variable `temporary`
```

## Edge cases

- A file with parser errors must not be auto-fixed.
- `--strict` changes warning exit status but does not change rule meaning.
- Suppression comments apply only to the documented line or region scope.

## Alternatives considered

- Start with a user-loadable plugin API. Deferred; the built-in rule contract
  should stabilize before exposing compiler internals to plugins.
- Run lint before type checking. Rejected because several useful rules require
  resolved symbols and pattern information.

## Open questions

- Whether lint configuration belongs in `sigil.toml` or a separate file.
- How rule identifiers map to the `L00xx` through `L04xx` ranges.

## Status

The linter is proposed. Its first implementation should be a separate analysis
layer over existing AST and semantic state, with no new language constructs.

## See also

- [Structured Type Diagnostics](034-structured-diagnostics.md)
- [Modules and Imports](013-modules.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
