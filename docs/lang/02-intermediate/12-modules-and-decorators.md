# Modules and Decorators

> **Status:** parser-only

## Overview

The parser accepts dotted imports, named imports with aliases, and decorators
placed immediately before declarations. It builds import and decorator AST
nodes, but does not load modules or apply decorators.

## Syntax

```text
import_statement = 'import', module_path, [ 'as', identifier ]
                 | 'from', module_path, 'import', import_name,
                   { ',', import_name }
module_path      = identifier, { '.', identifier }
import_name      = identifier, [ 'as', identifier ]
decorator        = '@', expression, newline, declaration
```

The current parser supports dotted `import` and `from` forms shown below. The
grammar also specifies an optional alias on a bare `import`, but the current
parser does not consume that alias. A decorator expression may be a call or
another expression accepted by the normal parser.

## Semantics

An `import` node stores the dotted module path. A `from` import stores the
module path plus imported name and alias pairs. A decorator node stores the
decorator expression and wraps the following declaration. Name resolution,
module loading, decorator invocation, and export behavior remain outside
parser support.

## Examples

```sigil
import stdlib.math
from math import sqrt as root
from app.math import sqrt, pow as power

@trace('admin')
function process(value: int32) -> int32:
  return value
```

## Edge cases

- Module paths require identifiers separated by dots.
- `from` imports require the `import` keyword and at least one name.
- An alias applies to one imported name and uses `as`.
- A decorator must be followed by a declaration; decorating an expression is a
  parse error.
- The grammar includes module and export declarations, but the current parser
  statement dispatcher does not implement those declarations.

## See also

- [Functions](../01-basics/07-functions.md) for declarations that decorators can
  precede.
- [Primitive types](../01-basics/03-primitive-types.md) for imported type names.
- [Intermediate index](README.md)
