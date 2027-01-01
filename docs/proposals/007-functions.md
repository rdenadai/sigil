---
sep: 007
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-18
superseded-by:
categories: [fundamentals]
depends-on: []
related: [021, 022, 086]
---
# Functions and Lambdas

> **Status:** implemented

**Guide:** [Functions and Lambdas](../lang/01-basics/07-functions.md). **Example:** [`07-functions.sl`](../examples/01-basics/07-functions.sl), [`07b-named-and-default-arguments.sl`](../examples/01-basics/07b-named-and-default-arguments.sl).

## Overview

Function declarations and lambda expressions are parsed into callable AST
nodes. `fn` and `function` are equivalent lexer spellings, and `main` is
recognized as the special entry declaration name. Named functions may appear
at top level or inside any function block.

## Syntax

```text
function       = ( 'fn' | 'function' ), name, '(', [ parameters ], ')',
                 [ '->', type ], ':', block
parameter      = identifier, [ ':', type ], [ '=', expression ]
lambda         = 'lambda', [ parameters ], [ '->', type ], '=>', expression
name           = identifier | 'main'
```

`λ` is another spelling of `lambda`. Lambda parameters may be untyped or annotated. A function body
is an indented block; a lambda body is one expression after `=>`, on the same
line. An indented block after `=>` is an error (`E0389`), also when it holds a
single expression: declare a local function instead. Inside brackets a line
break has no meaning, so there the expression may start on the next line.

The body of a lambda must fit its return type, as the value of a `return` must.
Without a written return type, the lambda takes the one expected where it is
used (`Callable[int32, int32]`, or the callback of a pipeline stage,
[SEP-029](029-lazy-pipeline-operations.md)), or else the type of its body. A lambda that
returns `None` drops the value of its body.

## Semantics

The parser stores parameter names, optional parameter types, defaults, and the
optional return type in the declaration node. `return` accepts an optional
expression. Calls accept positional arguments followed by named arguments.
Named arguments also work for constructors and instance methods:

```sigil
fn add(left: int32, right: int32 = left + 1) -> int32:
  return left + right

add(40, right=2)
add(left=40)
```

Defaults are evaluated at each call, only when omitted, and may reference
earlier parameters. Later parameters are not visible. The default of a function
declared in a body may also read the locals around that function. A name in it
always means the one visible where the function is declared, also when the call
is made where a parameter or local with the same name exists. Semantic analysis
rejects unknown or duplicate names, positional arguments after named ones,
and missing required arguments. A bare `return` is valid in a function that
returns `None`, and in a generator, where it ends the iterator
([SEP-041](041-generators-and-yield.md)). For the special entry point,
`fn main()` and `fn main() -> None` generate native status code `0`.
Use `fn main() -> int32` with an integer expression for an explicit status.
`fn main() -> Result[None, PipelineError]` is implemented by SEP-018:
`Ok(None)` exits with status `0`, while `Err(error)` is rendered to stderr and
exits nonzero. `Result[None, IoError]` works the same way with the record of
`std.files.io` (SEP-056), `Result[None, SharedError]` with the one of `std.system.shared`
(SEP-044), `Result[None, WorkerError]` with the one of `std.concurrent.worker` (SEP-045),
`Result[None, MatrixError]` with the one of `std.numbers.matrix` (SEP-059), and
`Result[None, RandomError]` with the one of `std.numbers.random` (SEP-060).
`Result[None, Error]` accepts all of them, and prints only the message (SEP-058). `async main` also accepts `Result[None, NetError]`
(SEP-040) and `Result[None, ProcessError]` (SEP-044).

An entry file may leave `main` out. The compiler then adds an empty
`fn main() -> None`, so the program runs the top-level statements in order, as
the initializer of any module does, and exits with status `0`. The rules for
top-level code stay the ones of a module ([SEP-013](013-modules.md)): `await`
needs an async function (E0374), `try` a function that returns `Result` (E0300),
and an effect needs a handler (E0375), so an error can only be handled in a
function that the script calls. The added `main` never changes what `check`
accepts.

The file must have at least one statement that does something: a call, an
assignment, or another expression. One with only declarations, bindings
included, is a library module; one with only declarations and tests is a test
file. `run` and `build` then fail with "has nothing to run" and exit with
status `1`; for a file with tests the message names `sigil test`. A C library
(`--emit=staticlib` or `shared`) needs no `main` and gets none, nor does a
program with C exports that links a C object with `--link-arg`, where the C
code may define `main`.

Top-level functions may appear before or after `main`. A named function inside
another function or block is visible from its declaration to the end of that
block and may capture external values by value. A captured variable cannot be
assigned inside the function, because the assignment would change only its copy.
This applies to `:=`, compound assignments and postfix `++` and `--`, including
when the captured variable holds a junction. Each write to the binding reports
`E0366`. To change a private copy, declare a local variable inside the function
with `let snapshot = value` and update `snapshot`.
A mutable field of a captured object can be assigned or updated, as in
`counter.value := 3` or `counter.value++`. The copy and the original refer to
the same object.

```sigil
fn main() -> int32:
  let base: int32 = 10
  fn add(value: int32) -> int32:
    return value + base
  return add(2)
```

Local functions may call themselves recursively. Their own closure is not
captured, so recursion does not create a reference cycle. The compiler does not
prove that recursive functions terminate.

## Examples

```sigil
function greet(name: string) -> string:
  return `hello, {name}`

fn main() -> None:
  print(greet('Ana'))
```

```sigil
fn main() -> None:
  return None
```

```sigil
fn main() -> int32:
  return 42

let pair: Callable[int32, int32, int32] = lambda left, right => left + right
let typed = lambda value: int32 -> int32 => value * 2
```

Function calls accept comma-separated positional or named expressions. Member
calls use the same syntax after member access. `...arguments` passes the elements
of a fixed tuple ([SEP-033](033-surface-ergonomics.md)). `**kwargs` and splats of
lists are not supported.

The callee or the receiver is read first, then the arguments run from left to
right, then the defaults of the omitted ones. Each part gives the value that it
read: when a later argument replaces the variable or the field, the call still
uses the earlier value, which stays alive until the call ends. The other
expressions with several parts follow the same rule. It also holds when an
argument suspends in an effect handler ([SEP-022](022-effects.md)).

`Callable[T1, T2, R]` describes a callable with parameters `T1`, `T2` and
return type `R`; `Callable[R]` describes a zero-argument callable. Typed
callables can be passed to functions and returned from functions:

```sigil
fn apply(operation: Callable[int32, int32]) -> int32:
  return operation(41)

fn make_adder(offset: int32) -> Callable[int32, int32]:
  return lambda value: int32 -> int32 => value + offset

fn main() -> int32:
  let result: int32 = apply(make_adder(1))
  return result
```

Named functions and lambdas are callable values. Local functions and lambdas
may capture local values; captured environments use reference-counted storage.
Generic local functions support inference and explicit type arguments:

```sigil
fn main() -> int32:
  fn identity[T](value: T) -> T:
    return value
  return identity(42)
```

Bare `Callable`
is parser-supported for compatibility but semantic analysis rejects it
wherever a type is written, as in `list[Callable]`. Use a typed `Callable[...]` signature.

SEP-022 specifies `Callable[P, R] & {E}` for a callable that may perform `E`
when invoked. Tasks carry no effect
set: `-> Task[T] & {E}` describes a factory that performs `E` when it runs, and
`async fn ... & {E}` or `Task[T] & {E}` with a non-empty set is rejected. See
[Async and Await](023-async-await.md).

Defaults require an explicit parameter type. Parameters may use earlier
parameters in their defaults, but cannot refer to themselves, later parameters,
or caller locals.

## Edge cases

- A function declaration requires `(`, `)`, `:`, and an indented body.
- `fn` and `function` are lowercase reserved words.
- `main` is special only in function declaration position.
- A nested `fn main` is invalid; only the program-level entry declaration may
  use that name.
- Local function names are not hoisted. A call before the declaration is invalid.
- `lambda => expression` has no parameters.
- A lambda in a class method cannot capture `self`, directly, with `super.name(...)`, or
  through a local alias, because the reference cycle would never be freed. It can capture `Weak(self)`
  ([SEP-092](092-weak-references.md)). A local taken from
  `self`, such as `let start = self.base` or the result of one of its methods,
  can be captured when its type shows that the value does not hold the receiver.
  The capture is rejected (`E0381`) when the type leads back to the class of
  `self`, through its fields or those of a derived class, or hides what the
  value holds: a protocol, a `Callable`, an iterator, a `Task` or a type
  parameter.
- The parser accepts `return` without a value; semantic validity is separate.
- The `reloadable` modifier is reserved ([SEP-026](026-hot-reload.md)).

## Local functions

A function declared inside another function body is a local function.
Local functions capture values from the enclosing scope, can recurse,
and may declare their own type parameters. Their layout is the same as
top-level functions; specialization happens at the call site, not at
declaration.

```sigil
fn main() -> int32:
    let base: int32 = 10
    fn add(value: int32) -> int32:
        return value + base

    fn sum_to(n: int32) -> int32:
        if n == 0:
            return 0
        return n + sum_to(n - 1)

    fn identity[T](value: T) -> T:
        return value

    let operation: Callable[int32, int32] = identity[int32]
    return add(2) + sum_to(4) + operation(1) - 10
```

A local function is a value of its declared type. Generics bind the
same way as top-level generic functions; the specialization is keyed
by the concrete type arguments at the call site. Bounds are checked at the
declaration and at each call ([SEP-021](021-generics.md)).

A generic local function may call itself, with the same or with other type
arguments, and may be declared in a generic function or method. Its body can use
the type parameters around it and their bounds. A type parameter with the name of
an enclosing one hides it; they stay different types, and a message writes the
inner one as `T'`.

A local function declaration does not leak outside its block. A local
function declared inside an `if` branch is unavailable after the branch
ends.

## See also

- [Variables](002-variables.md) for bindings that store lambdas.
- [Primitive types](003-primitive-types.md) for parameter and return annotations.
- [Operators](004-operators.md) for expression precedence.

## Revision history

### Update — 2026-12-28

- Linked function signatures to generics, effects and bound methods.

### Update — 2026-12-30

- Clarified that postfix updates assign to the binding under the same capture
  rules as other assignments. Code that previously changed a captured scalar
  or junction with `++` or `--` must use an explicit local copy or a mutable
  object field. See [#466](https://git.rdenadai.dev/rdenadai/sigil/issues/466).
