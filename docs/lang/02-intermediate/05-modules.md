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
are errors. Each module is limited to 10 MiB; a project may load up to 256
modules and 100 MiB total source, including standard modules. See runnable
coverage in [`12-modules-and-imports.sl`](../../examples/02-intermediate/12-modules-and-imports.sl)
and its local module source under [`app/`](../../examples/02-intermediate/app/).

## Standard library

**Status: partial.** [SEP-042](../../proposals/042-standard-library-modules.md)
adds `std.math` with `PI`, `TAU`, `E`, `clamp`, `radians`, `degrees`, `is_nan`,
`is_finite`, `sqrt`, `floor`, `ceil`, `trunc`, and `round`. Import it explicitly:

```sigil
import std.math as math

fn main() -> None:
    print(math.clamp(x=7, low=0, high=5))
    print(math.sqrt(16))
    print(math.round(2.5))  # 2: ties round to even
```

The five native functions take and return `float64`; arguments can widen under
the usual call rules.

`import std.math` looks only in the compiler's standard library. `import math`
still looks for a local `math.sl`. Rename any local `std/` directory whose
modules you import. `std` itself is not a module. See
[`12b-standard-math.sl`](../../examples/02-intermediate/12b-standard-math.sl)
for a runnable example. The remaining math functions, `std.io`, and `std.net` remain
unavailable.

[Previous: Classes](04-classes.md) | [Intermediate](README.md) | Next: [Decorators](06-decorators.md)
