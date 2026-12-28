---
sep: 013
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-29
superseded-by:
categories: [fundamentals, toolchain]
depends-on: []
related: [039, 042]
---
# Modules and Imports

> **Status:** implemented. Local `.sl` modules support imports, explicit exports,
> dependency analysis, native code generation, and ordered value initialization.

**Guide:** [Modules and Imports](../lang/02-intermediate/05-modules.md). **Example:** [`12-modules-and-imports.sl`](../examples/02-intermediate/12-modules-and-imports.sl).

## Overview

Sigil loads local `.sl` modules relative to the directory containing the entry
file. A dotted path maps to directories and a `.sl` filename: `app.math`
resolves to `app/math.sl`. Module declarations are optional for imported files;
when present, the declared path must match its file path. The entry file is the
program root and its `main` is the only executable entry point. An entry file
without `main` runs its top-level statements ([SEP-007](007-functions.md)).

## Syntax

Imports and module declarations are top-level forms. `import` may bind the
module's path-derived root namespace, or bind the full module directly under an
alias. Thus `import app.math` binds `app.math`, while
`import app.math as math` binds `math`. `from` imports one or more explicitly
exported names, with optional aliases.

```text
import_statement = 'import', module_path, [ 'as', identifier ]
                 | 'from', module_path, 'import', import_name,
                   { ',', import_name }
module_path      = identifier, { '.', identifier }
import_name      = identifier, [ 'as', identifier ]
```

`module_path` is a dotted list of identifiers. `import_name` allows a single
alias per imported name using the `as` keyword. A module declaration is
optional, appears at most once, and must match the file's path when present.

Only explicitly exported declarations and names can be imported. Supported
exported declarations are functions, classes, records, protocols, `let`, and
`const`:

```sigil
export fn double(value: int32) -> int32:
    return value * 2

export const ANSWER: int32 = 42
```

`export name, other_name` exports names already declared or imported in that
module, allowing a facade to re-export another module's public API. Exported
module-level values initialize once in dependency order before the entry
module's `main` runs.

`--check` reads imported files for parsing and semantic analysis but does not
create or modify build artifacts. Imports that resolve outside their source
root (the entry directory for local imports, the bundled root for `std.*`),
use symlinks, name missing modules or exports, or form a dependency cycle are
rejected with a source diagnostic. Only the entry file may define
`main`. Besides declarations, a module may have calls, assignments, and other
expressions with a value at its top level. An `if`, a loop, `match`, `try`,
`assert`, `return`, and an operator or a pipe on a line of its own are E0387
there: they belong in a function. A module graph is limited to 256 files and 100 MiB total source; each
individual file retains the CLI's 10 MiB limit.

## Semantics

An `import` node stores the dotted module path and optional module alias. A
`from` import stores the module path plus imported-name and alias pairs. The
loader parses each reachable file once, validates declared identities and
exports, rejects cycles, and returns dependency order. The analyzer gives each
module its own lexical scope, then codegen links its LLVM module with the
others and invokes each module initializer once before `main`.

A type exported by a module may be written with the module name wherever a type
is expected: `fs.File`, `boxes.Box[int32]`, `list[boxes.Item]`, or the base of a
class, as in `class Sub(boxes.Box[int32])`. A `match` pattern names a record or a class the
same way: `errs.Low { level } => level`. Modules may import one class under
different names, or have classes of the same name that others do not see. A
hierarchy tells its classes apart by their declarations, not by these names.

## Examples

```sigil
import app.math as math
from app.math import double as twice
```

```sigil
# app/math.sl
module app.math
export fn double(value: int32) -> int32:
    return value * 2

# main.sl
from app.math import double as twice
fn main() -> None:
    print(twice(21))
```

`std` is reserved as the first part of an import path. Explicit imports such as
`import std.numbers.math` load files shipped with the compiler;
[SEP-042](042-standard-library-modules.md) lists them. The first part of a path
can also name a package from `sigil.toml`
([SEP-039](039-package-manager.md)). Other paths resolve under the entry
directory, or under the folder of `sigil.toml` in a project, so `import math` still looks for a local `math.sl`.
An existing local `std/` directory must be renamed if its modules are imported.

## Edge cases

- Module paths require identifiers separated by dots; trailing or leading
  dots are syntax errors.
- `from` imports require the `import` keyword and at least one name.
- An alias applies to one imported name and uses `as`.
- `module` and `export` are only valid at module scope.
- Duplicate local names, duplicate module declarations, and a module path that
  disagrees with its source path are errors.
- Cyclic imports are rejected and report the cycle chain.
- Module count and total source size have explicit limits to bound compiler
  memory and import-graph work.
- `export` does not implicitly expose sibling declarations; every imported
  name must be listed explicitly.
- Dotted module paths share the parser's identifier rules; numeric segments
  are not allowed.

## Status

Implemented across parser, module loading, semantic analysis, LLVM codegen, and
native linking. Local modules support explicit exports and re-exports, aliases,
cycle diagnostics, imported functions and types, shared exported values, and
dependency-ordered initialization. Packages belong to
[SEP-039](039-package-manager.md) and the standard modules to
[SEP-042](042-standard-library-modules.md).

## See also

- [Decorators](014-decorators.md) for `@expr` declarations that follow imports.
- [Functions](007-functions.md) for declarations that imports
  bring into scope.
- [Primitive types](003-primitive-types.md) for imported type
  names.
- [Standard Library Modules](042-standard-library-modules.md) for the `std`
  root and its modules.
- [Package Manager](039-package-manager.md) for modules of other packages.
- [SEP index](README.md)

## Revision history

### Update — 2026-12-28

- Linked import resolution to package management and the standard library module
  layout.
