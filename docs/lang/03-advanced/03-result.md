# Result and `try`

**Status: implemented.** See [SEP-018](../../proposals/018-result-and-try.md).

Use `Result[T, E]` when a function can produce either a successful value of
type `T` or an error of type `E`. `Ok(value)` and `Err(reason)` tell the caller
which happened. Zero can be a normal value in one function and invalid input
in another; it does not need to double as an error code.

## Pass an Error Back to the Caller

```sigil
fn validate_quantity(quantity: int32) -> Result[int32, string]:
    if quantity < 1:
        return Err('quantity must be positive')
    return Ok(quantity)

fn with_spare(quantity: int32) -> Result[int32, string]:
    let valid = try validate_quantity(quantity)
    if valid == 2147483647:
        return Err('no room for a spare item')
    return Ok(valid + 1)
```

`with_spare(2)` gets `Ok(2)` from validation. `try` unwraps it to `2`, so
the function can add a spare and return `Ok(3)`. For `with_spare(0)`, `try`
returns the validation error from `with_spare` before the addition. This is
why `with_spare` must be able to return a compatible `Result`.

The largest `int32`, `2147483647`, passes validation but leaves no room for
another item. `with_spare` returns its own `Err` before adding: overflowing an
integer would stop the program, and `try` only handles a returned `Result`.

## Several Types of Error

**Status: implemented.** See [SEP-120](../../proposals/120-closed-error-sets.md).

There are two ways to return errors of several types. Choose one for each signature.

| Error type | Accepts | A `match` on the error |
| --- | --- | --- |
| `Result[T, Union[IoError, ConfigError]]` | The named types, and no other | Needs an arm for every member, or `_` |
| `Result[T, Error]` | Every record and object with a `message: string` | Needs a `_` arm, because the set is open |

Use `Result[T, E]` for one type of failure. Use a closed set when the caller should know every
failure:

```sigil
fn load(path: string) -> Result[string, Union[IoError, ConfigError]]:
    let text = try fs.read_text(path)
    return Ok(try parse(text))

fn checked(path: string) -> Result[string, Union[ConfigError, PolicyError, IoError]]:
    let text = try load(path)
    if text == 'blocked':
        return Err(PolicyError { message: 'denied' })
    return Ok(text)

fn report(path: string) -> None:
    match checked(path):
        Ok(value) => print(value)
        Err(error) => print(match error:
            io: IoError => 'io'
            config: ConfigError => config.message
            policy: PolicyError => policy.message
        )
```

`try` adds a single type to the set, or passes a smaller set on to a wider one. The order of the
members does not matter, and the arm that runs follows the type of the error. Two records with the
same fields stay two types. `try` is error E0300 when the set of the caller lacks a member that can
arrive, and when the error is an open `Error`, whose type is not known.

A new member of a public set stops the compilation of each complete `match` with E0320, which names
the member. It also stops each function that passes the set on without that member. Treat it as a
change of the API. A `_` arm accepts new members silently, and an arm with a guard does not cover
its member.

A protocol such as `Error` cannot be a member of a union. Use `Result[T, Error]` for an open
extension point, such as a host of plugins. It does not accept a closed set through `try`: match the
set and return each member. See [Errors and resources](02-protocols.md#errors-and-resources).

Run [`16m-closed-error-sets.sl`](../../examples/03-advanced/16m-closed-error-sets.sl) to see each
member arrive.

## Ignore a Result on Purpose

A call that can fail cannot stand alone, because its error would disappear:

```sigil
fn save(text: string) -> Result[None, string]:
    return text == '' ? Err('nothing to save') : Ok(None)

fn main():
    let _ = save('')     # `save('')` alone is error E0437
```

`let _ =` says that the program does not care. The same holds for `await save_later()`, for
`spawn(save_later())`, and for `names |> each(show)`, which are written with `try` where the
function can pass the error on.

## Recover Locally or Inspect the Result

Use `try:` and `catch` when this function can decide what to do about an error.
Here a rejected quantity falls back to zero:

```sigil
fn quantity_or_zero(quantity: int32) -> Result[int32, string]:
    try:
        return Ok(try validate_quantity(quantity))
    catch Err(error):
        return Ok(0)
    finally:
        print('finished')
```

`quantity_or_zero(2)` keeps the valid quantity and returns `Ok(2)`.
`quantity_or_zero(0)` catches the validation error and returns `Ok(0)`.
A name declared inside `try:` ends with that block. `catch`, `finally` and the
code after them cannot read it, because the block may have failed before the
declaration. Declare the name above `try:` to use it in all of them.

The `finally` block runs before either return completes. Put cleanup there and
return from the `try` or `catch` body; `finally` cannot contain `return` or
handler-clause `abort`. Outside a handler clause, `catch` needs a function that
returns `Result`: only a `try` expression can fail, and it needs one too.

### Each Call That Can Fail Takes `try`

A `try:` block does not unwrap anything by itself. It only says where a failed `try` goes:

```sigil
import std.files.fs as fs
from std.files.io import IoError

fn first_line(path: string) -> Result[string, IoError]:
    try:
        let file = try fs.open(path)      # on failure, jump to `catch`
        let line = try file.read_line()   # runs only if `open` worked
        return Ok(line ?? '')
    catch Err(error):
        print(`caught: {error.message}`)
        return Ok('fallback')
    finally:
        print('finally')

fn main() -> None:
    print(first_line('/no/such/file'))
```

This prints:

```text
caught: open '/no/such/file': No such file or directory
finally
Ok(fallback)
```

| Where the `try` is | A failure goes to |
|---|---|
| inside a `try:` block with `catch` | the `catch` of that block; the rest of the block does not run |
| outside any `try:` block | the caller, as the `Err` of this function |

An error leaves a `catch` only when you return it, such as with `return Err(error)`.

Without `try`, a call gives the `Result` itself, also inside the block:

- `let file = fs.open(path)` makes `file` a `Result`, so `file.read_line()` does not compile.
- A call whose `Result` you do not use, such as `fs.write_text(path, text)` alone on a line, is error E0437.
- `let _ = fs.write_text(path, text)` ignores the failure on purpose.

### `try` or `match`

Use `try` when only the successful value matters at that place. Use `match` when one call needs its own
handling, such as a default value for a file that may not exist:

```sigil
import std.files.fs as fs

fn greeting(path: string) -> string:
    return match fs.read_text(path):
        Ok(text) => text
        Err(_) => 'hello'

fn main() -> None:
    print(greeting('/no/such/file'))      # hello
```

An `Err` that a `match` takes does not reach a `catch`: the `match` already handled it. Only `try` leads there.

Run [`17-result-and-try.sl`](../../examples/03-advanced/17-result-and-try.sl)
to see both `with_spare` errors and how `quantity_or_zero` handles success
and recovery:

```text
quantity: 3
error: quantity must be positive
error: no room for a spare item
finished
quantity: 2
finished
quantity: 0
```

Use [pattern matching](../02-intermediate/07-match.md) to inspect a `Result`
without propagating it. In the
[temperature monitor](../temperature-monitor.md#3-validate-each-sensor-reading),
`main() -> None` handles each result inside its loop:

```sigil
    for reading in readings:
        match validate(reading):
            Ok(valid) => report_alert(valid)
            Err(reason) => print(reason)
```

That choice makes the difference between logging one bad reading and
returning early from the whole batch.

[Previous: Protocols](02-protocols.md) | [Advanced](README.md) | Next: [Junctions](04-junctions.md)

Designed in: [SEP-018: Result and Try](../../proposals/018-result-and-try.md), [SEP-120: Closed Error Sets](../../proposals/120-closed-error-sets.md).
