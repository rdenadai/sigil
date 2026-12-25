# Modules and Imports

**Status: implemented.** See [SEP-013](../../proposals/013-modules.md).

Modules organize declarations across local `.sl` files. A dotted path maps to a
file beneath the entry file's directory: `app.math` resolves to
`app/math.sl`. Module declarations are optional, but when present must match
the file path. Imports run once per program in dependency order. Only the file
that you run may have `fn main()`.

`import app.math` binds the path-root name `app`, so qualified access uses
`app.math.double`. `import app.math as math` binds the full module under `math`.
Modules expose only names named by `export`. A facade can import and re-export
an existing public name:

```sigil
# app/math.sl
module app.math
export fn double(value: int32) -> int32:
    return value * 2

# main.sl
import app.math as math
from app.math import double as twice

fn main() -> None:
    print(math.double(3))
    print(twice(4))
```

A module's types are used the same way, in annotations and type arguments:
`fn close(file: fs.File) -> None` after `import std.files.fs as fs`, or
`list[app.Item]`. A pattern takes them too: `app.Item { name } => name`. A class can only extend a class imported by name.

`--check` reads imported sources but creates no build artifacts. Missing
modules or exports, cyclic imports, path escapes, and symlinked module files
are errors. Each module is limited to 10 MiB; a project may load up to 256
modules and 100 MiB total source, including standard modules. See runnable
coverage in [`12-modules-and-imports.sl`](../../examples/02-intermediate/12-modules-and-imports.sl)
and its local module source under [`app/`](../../examples/02-intermediate/app/).

## Standard library

A standard module comes with the compiler and is imported like any other:

```sigil
import std.numbers.math as math

fn main() -> None:
    print(math.sqrt(16))
```

[Standard library](../std/README.md) lists the modules: files, paths, streams,
math, program arguments, child processes, shared memory, and the network. The
name `std` is reserved, so a local folder named `std` cannot be imported.

Modules of other packages are imported the same way, with the dependency name
as the first part of the path. See [Packages](10-packages.md).

[Previous: Classes](04-classes.md) | [Intermediate](README.md) | Next: [Decorators](06-decorators.md)

Designed in: [SEP-013: Modules and Imports](../../proposals/013-modules.md), [SEP-042: Standard Library Modules](../../proposals/042-standard-library-modules.md).
