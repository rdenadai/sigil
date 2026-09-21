---
sep: 013
status: partial
proposed: 2026-09-11
approved: 2026-09-11
implemented: 
superseded-by:
---
# Modules and Imports

> **Status:** partial

## Overview

The parser accepts dotted `import` statements and `from module import name`
clauses with optional `as` aliases. It records the module path and imported
names as AST nodes. Module loading and symbol resolution belong to the
analyzer and runtime stages.

## Syntax

Imports currently parse, but semantic analysis rejects module paths because
module loading and imported-name resolution are not implemented. The `math`
and `stdlib.math` examples below are illustrative syntax, not available
standard-library APIs.

```text
import_statement = 'import', module_path, [ 'as', identifier ]
                 | 'from', module_path, 'import', import_name,
                   { ',', import_name }
module_path      = identifier, { '.', identifier }
import_name      = identifier, [ 'as', identifier ]
```

`module_path` is a dotted list of identifiers. `import_name` allows a single
alias per imported name using the `as` keyword.

## Semantics

An `import` node stores the dotted module path and any alias. A `from` import
stores the module path plus imported name and alias pairs. The grammar also
defines `module` and `export` declarations for re-export and named module
metadata; these forms are not yet dispatched by the current parser.

## Examples

```sigil
import stdlib.math

from math import sqrt
from math import sqrt as root
from app.math import sqrt, pow as power
```

Imports may appear at the top of a file or before any declaration in the
program body.

## Edge cases

- Module paths require identifiers separated by dots; trailing or leading
  dots are syntax errors.
- `from` imports require the `import` keyword and at least one name.
- An alias applies to one imported name and uses `as`.
- The grammar includes module and export declarations, but the current
  parser statement dispatcher does not implement those declarations.
- Dotted module paths share the parser's identifier rules; numeric segments
  are not allowed.

## See also

- [Decorators](014-decorators.md) for `@expr` declarations that follow imports.
- [Functions](007-functions.md) for declarations that imports
  bring into scope.
- [Primitive types](003-primitive-types.md) for imported type
  names.
- [Intermediate index](README.md)
