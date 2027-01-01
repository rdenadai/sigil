---
sep: 018
status: implemented
proposed: 2026-09-11
approved: 2026-09-12
implemented: 2026-09-24
superseded-by:
categories: [errors, fundamentals]
depends-on: [007]
related: [028, 061]
---
# Result and Try

> **Status:** implemented. `Result[T, E]` constructors, `Ok`/`Err` patterns,
> `try expression`, `try` handlers, `finally`, and native `PipelineError`
> reporting are implemented.

**Guide:** [Result and `try`](../lang/03-advanced/03-result.md). **Example:** [`17-result-and-try.sl`](../examples/03-advanced/17-result-and-try.sl).

## Overview

`Result` is the implemented success-or-failure value convention. The
expression form `try expression` propagates failure, while a `try`
statement provides a handler block. Ternary expressions retain `?`, so
error propagation does not use that symbol. `Result` is a conventional
domain type, not a special type declaration production.

Internally, `Err` uses tag `0` and `Ok` uses tag `1`. This is an LLVM codegen
detail, not a stable external ABI.
Pipeline failures use a concrete error record rather than a process abort. This
section is the canonical owner of its shape and codes; iterator and pipeline
proposals reference it.

```sigil
record PipelineError:
    code: string
    message: string
```

It is an ordinary record of `std.language.core`, so it needs no import, and `error.code` and
`error.message` are its fields. It has a `message`, so it satisfies the protocol
[`Error`](058-core-protocols.md): `try`, and a `for` over an iterator, return it from a
function whose result is `Result[_, Error]`. Only modules of `std` can build one, to end
a generator; a program gets error `E0300`.

The stable codes are `source_mutated`, `negative_take`, `negative_skip`, `closed`,
`invalid_data`, and `io_failure`, and `csv` of [SEP-066](066-csv.md). Allocation and construction failures are not part of this
initial code set; they remain process-level runtime failures until a separate
error contract is accepted.

The lazy iterator and pipeline proposals use the implemented Result semantics,
including the compiler-owned unit representation for `Result[None, E]`.

## Per-feature status

| Feature | Status | Notes |
|---|---|---|
| `try expression` | implemented | Produces `TRY_EXPRESSION`, unwraps `Ok`, propagates `Err`, and requires the enclosing function to return a compatible `Result`. |
| `try:` statement | implemented | Protected Result operations route matching failures to handlers. |
| `catch` / `finally` | implemented | `Err` payloads bind in catch scope; `finally` runs on normal, handled, unhandled, and terminal exits. |
| `Result` type | implemented | Generic type written `Result[T, E]`; `Ok(value)` and `Err(error)` use contextual typing and support distinct success and error payload types, including managed values in records, generics, and containers. `None` is not a valid payload arm. |
| `Result[None, E]` | implemented | `None` success payloads use a compiler-owned unit byte. |
| `PipelineError` | implemented | Iterator failures carry a code and a message, satisfy `Error`, and convert to it; native `main` reports them to stderr. |

## Syntax

A result is written `Ok(value)` or `Err(error)`. Each names only one of the two
types, so the other comes from the declared type, the parameter or the return
type. Without one the variable has no concrete type (`E0373`):

```sigil
let success: Result[int32, string] = Ok(42)
let failure: Result[int32, string] = Err('bad input')
```

In a `match` or a ternary the other arms give it too. `Ok(0)` below takes the error type of
`parse`, and two arms such as `Ok(1)` and `Err('odd')` complete each other:

```sigil
let number = text == '' ? Ok(0) : parse(text)        # the Result of `parse`
```

An `Ok` whose value does not fit the success type of the other arms is `E0307`.

Application code can propagate a pipeline error with `try` from a compatible
Result-returning function. A `main` return boundary reports process-facing
errors:

```sigil
fn main() -> Result[None, PipelineError]:
    let rows = try read_rows() |> to_list()
    print(len(rows))
    return Ok(None)
```

When `main` returns `Ok`, the process exits with status `0`. When it returns
`Err(PipelineError)`, the compiler prints
`pipeline error [code]: message` to stderr and exits nonzero. The exact
nonzero status is an implementation detail; the error code and message are
the stable observable data. This boundary lets native tests observe errors
without requiring `match`.

A `match` on a `Result` may leave out the final `_` when its arms cover every `Ok` and
every `Err`, and may also keep it: see
[SEP-043](043-union-type-patterns.md#coverage-of-parts).

**Standard error records (SEP-040, SEP-044, SEP-045, SEP-056, SEP-059, SEP-060):** `main` may return
`Result[None, IoError]`, `Result[None, SharedError]`, `Result[None, WorkerError]`,
`Result[None, MatrixError]`, or `Result[None, RandomError]`, and `async fn main`
also `Result[None, NetError]` or `Result[None, ProcessError]`, after explicitly
importing the error type from its `std` module.
`Ok(None)` exits successfully; `Err` prints the name of its `reason` and the `message`, and exits nonzero. An async main using
both error domains must handle or translate one before using `try` to
propagate the other; no implicit conversion or record Union is promised.
[SEP-061](061-errors-of-the-standard-library.md) owns these records and their reasons. This addition does not change
the currently implemented `PipelineError` boundary or `Result` layout.

The expression form is `try expression`:

```sigil
fn compute(input: string) -> Result[int32, string]:
    let parsed: int32 = try parse(input)
    return Ok(parsed)
```

A `try` statement has handlers and an optional `finally` block. There is no
`raise`: a function fails by returning an `Err`.

```sigil
fn parse(input: string) -> Result[int32, string]:
  return input == '' ? Err('empty') : Ok(42)

fn load(input: string) -> Result[int32, string]:
  try:
    let value = try parse(input)
    return Ok(value)
  catch error:
    return Err(`cannot load: {error}`)
  finally:
    print('done')
```

## Semantics

Successful computation carries an `Ok` value; failed computation carries an
`Err` value. `try expression` evaluates its operand once, continues with the
unwrapped `Ok` payload, or returns the first compatible `Err` from the current
function. An error that is a member of the function's error union is converted to
that union. Managed payloads are retained or released according to ownership.
Handler statements select matching `Err` payloads, and `finally` executes once
on normal, handled, unhandled, and terminal exits.
`return` and handler-clause `abort` inside `finally` are rejected: cleanup
cannot replace the result of the protected computation or handler. A local
function declared in `finally` may return from its own body. A `try` expression
in `finally` requires an exhaustive catch inside cleanup; an error cannot
replace the result being cleaned up. Loops over `Iterator[T]` are rejected in
`finally` because they can propagate `PipelineError` (SEP-022).
With algebraic effects, `finally` must not suspend: direct `perform` and calls
that may perform a user effect are rejected (SEP-022). Pure cleanup remains
valid. Synchronous `Blocking` calls are allowed because they do not suspend
an effect continuation.

Each `try`, `catch` and `finally` block has its own scope, like any other
block. A name declared in the `try` block is not visible in its `catch` and
`finally` clauses or after the statement: the block may have stopped before
the declaration, so the name could hold no value. Declare the name before the
`try` to use it there. A block may hide a name of the enclosing scope.

### Discarded results

A statement cannot drop a `Result` (`E0437`): a failure would disappear without a word.

```sigil
save()               # E0437
try save()           # an `Err` goes to the caller
let _ = save()       # dropped on purpose
```

- The rule is for every statement whose value is a `Result`: a call of a function, a method, or
  a value, an `await`, a `perform`, a `try` around one more `Result`, a pipe such as
  `xs |> each(f)`, a conditional expression, and an arm of a `match` statement.
- `spawn(work())` as a statement keeps no handle, so nobody could see the `Err` of a Task that
  gives a `Result`. It is the same error; write `let _ = spawn(work())`.
- A value whose type is a type parameter is not a `Result` for the generic function, also when a
  caller uses it with one.
- Any other value can be dropped, such as the `Option` of `map.remove`. There is no mark for
  functions whose value matters.
- A name that holds a `Result` and is never read is for the linter (`unused-variable`).

## Type naming

Algebraic generic types use TitleCase: `Option[T]`, `Result[T, E]`, and
`Union[T, U]`. Lowercase spellings remain accepted as aliases. Primitive and
collection types remain lowercase (`int32`, `list[T]`, `map[K, V]`).

`Option[T]` accepts either `None` or a value assignable to `T`; the analyzer
auto-wraps the latter for ergonomic declarations.

The lazy iterator and pipeline SEPs use the implemented `Result[..., E]`,
`try expression`, unit representation, and `main` observation boundary from
this SEP.

## Planned: postfix `!`

Approved on 2027-01-01 and not implemented ([#881](https://git.rdenadai.dev/rdenadai/sigil/issues/881)). `expression!` is the short form of
`try expression`: it unwraps `Ok` and returns `Err` from the enclosing function, with the same
rules for the types. It binds like a member access or a call, so it chains:

```
let port = load(path)!.server()!.port
```

- `try expression` stays valid, and the `try:` statement does not change.
- `!=` is still one token. Write `a! == b` to propagate and then compare.
- `![` where a value starts is an array literal. After a value, `value![i]` propagates and then
  indexes. `m![` with the three characters touching stays a matrix literal, so a variable named
  `m` needs `(m!)[0]`.
- `?.` stays the safe access of `Option` and `?` stays the ternary.
- The implementation waits for the removal of the Python compiler. The compiler and the standard
  library use the form only after a release has it.

## Edge cases

- `?` is the ternary operator and stays in that role. Error propagation
  uses `try expression`. See [Operators](004-operators.md).
- `try:` is a statement and must be followed by an indented block.
- `try expression` is an expression and does not use a colon.
- A catch pattern is optional; `catch as name` is also allowed by the grammar.
- Outside a handler clause, a `catch` in a function that does not return
  `Result` is rejected (E0300): nothing in its `try` block can fail.
- A `finally` clause follows all catch clauses.

## See also

- [Match expressions](015-match.md)
- [Control flow](006-control-flow.md)
- [Functions](007-functions.md)
- [Operators](004-operators.md) for the ternary `?` and
  math aliases.
- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Lazy Pipeline Operations](029-lazy-pipeline-operations.md)

## Revision history

### Update — 2026-12-28

- Indexed error propagation alongside language fundamentals. Linked iterator errors
  and standard library errors.

### Update — 2027-01-01

- Added the planned postfix `!`, because writing `try` before every call that can fail is
  repetitive. `?` was not chosen: it is the ternary, and `?.` is the safe access of `Option`, so it
  needed a rule about spaces or a tie break. `.?` was not chosen: it reads like `?.` reversed. The
  change is additive, and nothing is implemented yet ([#881](https://git.rdenadai.dev/rdenadai/sigil/issues/881)).
