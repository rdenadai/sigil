---
sep: 002
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-18
superseded-by:
categories: [fundamentals]
depends-on: []
related: [003]
---
# Variables and Constants

> **Status:** implemented
> `let`, `const`, `=`, `:=`, and the compound assignment operators listed on
> the operators page. The example file `02-variables.sl` exercises these
> forms end-to-end through codegen.

**Guide:** [Bindings and Assignment](../lang/01-basics/02-bindings.md). **Example:** [`02-variables.sl`](../examples/01-basics/02-variables.sl).

## Overview

`let` and `const` introduce named bindings. The current parser accepts an
optional type annotation and an optional initializer. Assignment expressions
use `=`, `:=`, or a compound assignment operator. Mutability, scope, and
const enforcement are semantic concerns.

## Syntax

```text
declaration = ('let' | 'const'), identifier, [ ':', type ],
              [ '=', expression ]
assignment  = target, ('=' | ':=' | compound_operator), expression
target      = identifier | member_access
```

The EBNF lists additional declaration qualifiers, but the current parser's
declaration dispatcher handles `let` and `const`.

## Semantics

The parser stores the binding name, declaration kind, optional declared type,
and initializer as separate AST fields. With an initializer, the parser can
derive a basic annotation from the literal node when no type was written.
Without an initializer, a name of a basic type, also under an alias, starts at `0`,
`false`, or empty text. A name of any other type is error `E0300`.

`=` is for the first write to a target. `:=` is an assignment expression for a
target that is already initialized and evaluates to the assigned value.
Compound assignments also require an initialized target. The analyzer checks
target existence, mutability, initialization state, and type compatibility.

`let _ = value` evaluates the value and drops it at once, as the statement
`value` does, because nothing can name it. A file, a socket or a lock that only
this value held is released there, not at the end of the block. If something
else holds the value, it stays. This is true at module scope too. `const _` is
the same. The other places that take `_`:

| Place | The value is dropped |
| --- | --- |
| `let (_, b) = value`, and record, class and nested patterns | at the end of the statement |
| `Ok(_)` and other `match` patterns | when the `match` has finished with its subject |
| `for _ in values` | at the end of each iteration; a collection keeps its elements |
| `let _ = spawn(f())` | the handle at once; the Task goes on ([SEP-023](023-async-await.md)) |
| `let _ = f()` with an async `f` | at once; the body never runs |

One limit: in a function that performs an [effect](022-effects.md), a value that
an expression only passes through, as the `Result` in `let _ = try perform f()`
or the tuple in `let (_, b) = (perform f(), 1)`, stays until the function
returns. `let _ = perform f()` has no such value and drops at once.

## Examples

```sigil
let name: string = 'Ana'
let age = 30
const limit: int32 = 100
age := age + 1
```

Compile-time array lengths may use the current known value of a binding. The
array keeps that value even if the binding is reassigned later:

```sigil
let length: int8 = 2
let values: array[int8, length] = ![10, 20]
length := 3
```

## Edge cases

- `let` and `const` are lowercase reserved words.
- A missing initializer is syntactically accepted by the current parser, even
  though the normative EBNF presents `=` as required.
- A missing type after `:` is a parse error.
- A method that changes an array, list, set or map is rejected when the receiver
  is a `const` binding, a `const` class field or a record field. The check looks
  at the name that the call uses: an alias declared with `let`, or a parameter,
  can still change the same collection.
- A `const` binding of a class object only fixes the name.
- `_` is a pipe placeholder, not a valid type annotation.
- Assignment to a literal or other non-target expression is rejected.

## See also

- [Primitive types](003-primitive-types.md) for annotation names and defaults.
- [Operators](004-operators.md) for assignment precedence.
- [Pipe operator](011-pipe.md) for the `_` placeholder.

## Revision history

### Update — 2026-12-28

- Linked binding rules to primitive types for reviews of inferred variable types.
