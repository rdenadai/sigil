# Functions and Lambdas

> **Status:** parser-only

## Overview

Function declarations and lambda expressions are parsed into callable AST
nodes. `fn` and `function` are equivalent lexer spellings, and `main` is
recognized as the special entry declaration name. Type checking, invocation,
returns, and code generation are not provided by the parser.

## Syntax

```text
function       = [ 'fn' | 'function' ], name, '(', [ parameters ], ')',
                 [ '->', type ], ':', block
parameter      = identifier, [ ':', type ]
lambda         = 'lambda', [ parameters ], [ '->', type ], '=>', expression
name           = identifier | 'main'
```

The parser also accepts the special lambda keyword `lambda` and its lexer
symbol form. Lambda parameters may be untyped or annotated. A function body
is an indented block; a lambda body is one expression after `=>`.

## Semantics

The parser stores parameter names, optional parameter types, and the optional
return type in the declaration node. `return` accepts an optional expression.
The parser does not infer an implicit return, enforce return types, or verify
that calls match signatures. A final expression is therefore only an AST
statement until later stages define its return behavior.

## Examples

```sigil
function greet(name: string):
  return `hello, {name}`

fn main() -> None:
  greet('Ana')

let pair = lambda left, right => left + right
let typed = lambda value: int32 -> int32 => value * 2
```

Function calls accept comma-separated expressions. Member calls use the same
call syntax after member access.

`Callable[T1, T2, R]` describes a callable with parameters `T1`, `T2` and
return type `R`. Lambdas may capture local values; captured environments use
reference-counted storage.

## Edge cases

- A function declaration requires `(`, `)`, `:`, and an indented body.
- `fn` and `function` are lowercase reserved words.
- `main` is special only in function declaration position.
- `lambda => expression` has no parameters.
- The parser accepts `return` without a value; semantic validity is separate.
- Async, reloadable, effect, and other declaration modifiers in the EBNF are
  not all dispatched by the current parser.

## See also

- [Variables](02-variables.md) for bindings that store lambdas.
- [Primitive types](03-primitive-types.md) for parameter and return annotations.
- [Operators](04-operators.md) for expression precedence.
