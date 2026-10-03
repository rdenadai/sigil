# Modules and Imports

**Status: implemented.** See [SEP-013](../../proposals/013-modules.md).

Modules organize declarations across local `.sl` files. A dotted path maps to a
file beneath the entry file's directory: `app.math` resolves to
`app/math.sl`. Module declarations are optional, but when present must match
the file path. Imports run once per program in dependency order.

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

`--check` reads imported sources but creates no build artifacts. Missing
modules or exports, cyclic imports, path escapes, and symlinked module files
are errors. Each module is limited to 10 MiB; a project may load up to 256 local
modules and 100 MiB total source. The standard library is not implicitly searched. See runnable
coverage in [`12-modules-and-imports.sl`](../../examples/02-intermediate/12-modules-and-imports.sl)
and its local module source under [`app/`](../../examples/02-intermediate/app/).

[Previous: Classes](04-classes.md) | [Intermediate](README.md) | Next: [Decorators](06-decorators.md)
