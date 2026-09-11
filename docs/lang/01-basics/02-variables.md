# Variables and Constants

> **Status:** parser-only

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

`:=` is not a separate declaration form. It is an assignment expression and
can rebind an identifier or assign through member access. The parser does not
check whether the target exists, whether `const` is reassigned, or whether a
value matches its annotation.

## Examples

```sigil
let name: string = 'Ana'
let age = 30
const limit: int32 = 100
age := age + 1
```

## Edge cases

- `let` and `const` are lowercase reserved words.
- A missing initializer is syntactically accepted by the current parser, even
  though the normative EBNF presents `=` as required.
- A missing type after `:` is a parse error.
- `_` is a pipe placeholder, not a valid type annotation.
- Assignment to a literal or other non-target expression is rejected.

## See also

- [Primitive types](03-primitive-types.md) for annotation names and defaults.
- [Operators](04-operators.md) for assignment precedence.
- [Pipe operator](../02-intermediate/10-pipe.md) for the `_` placeholder.
