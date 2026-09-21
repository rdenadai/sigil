# Modules and Imports

**Status: partial.** See [SEP-013](../../proposals/013-modules.md).

Modules organize declarations across files. `import` loads a module and `from`
selects names from it. Aliases keep imported names unambiguous.

The following is illustrative parser syntax, not a runnable multi-file program.
Imports currently parse but fail semantic analysis because module loading and
symbol resolution are not implemented. Sigil does not currently provide a
compiler-registered `math` or `stdlib.math` module.

```sigil
import stdlib.math
from math import sqrt as root
```

Use [`12-modules-and-imports.sl`](../../examples/02-intermediate/12-modules-and-imports.sl)
as the coverage program and consult the SEP before designing a multi-file
project.

[Previous: Classes](04-classes.md) | [Intermediate](README.md) | Next: [Decorators](06-decorators.md)
