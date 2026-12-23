---
sep: 002
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-18
superseded-by:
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
Without an initializer, the parser may create a type-specific default node.

`=` is for the first write to a target. `:=` is an assignment expression for a
target that is already initialized and evaluates to the assigned value.
Compound assignments also require an initialized target. The analyzer checks
target existence, mutability, initialization state, and type compatibility.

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
