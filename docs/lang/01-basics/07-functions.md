# Functions and Lambdas

**Status: implemented.** See [SEP-007](../../proposals/007-functions.md).

Use a function to name a calculation and call it with different inputs. `fn`
introduces the function; `-> int32` below says that callers receive an integer.

## A script without `main`

A program starts at `fn main()`. A short script can leave it out: its top-level
statements then run from top to bottom.

```sigil
let name = 'Ana'
print(`Hello, {name}!`)
```

Only declarations, assignments, and calls can stand at the top level. An `if`, a
loop, `match`, `assert`, `try`, or `await` needs a function, so write `fn main()`
when you need one. A file with only declarations is a module for other files to
import: `sigil run` says that it has nothing to run. See
[`11-script-without-main.sl`](../../examples/01-basics/11-script-without-main.sl).

## Tail recursion

A function can pass the next state directly to itself. Both normal and
optimized builds reuse the frame for simple scalar calls like this one.

```sigil
fn total(n: int64, acc: int64 = 0) -> int64:
    requires n >= 0
    decreases n
    if n == 0:
        return acc
    return total(n - 1, acc + n)
```

The [runnable example](../../examples/04-expert/30d-tail-recursion.sl)
sums ten million integers. Each step checks the new arguments and the
decrease. No annotation is needed. A missing base case can still run forever.

**Scope.** Use a synchronous module function with simple scalar
parameters and a scalar or `None` result. In `return n + total(n - 1)` the
addition still needs its caller. Mutual recursion, postconditions, live
cleanup and calls inside unsafe blocks or exception handlers
have no stack guarantee. See [SEP-124](../../proposals/124-automatic-tail-recursion-elimination.md).

## Defaults and Named Arguments

Defaults keep the common call short. Names make it clear which setting a
caller wants to change:

```sigil
fn scale(value: int32, factor: int32 = 2, offset: int32 = 0) -> int32:
    return value * factor + offset

let d = scale(10)
let e = scale(10, offset=100)
let f = scale(10, factor=3)
```

| Call | Result | Why |
|---|---|---|
| `scale(10)` | `20` | Both defaults apply: `10 * 2 + 0`. |
| `scale(10, offset=100)` | `120` | `factor` still defaults to `2`; only `offset` changes. |
| `scale(10, factor=3)` | `30` | `offset` still defaults to `0`. |

Positional arguments come before named ones. A default expression runs when
its argument is omitted, and it may use an earlier parameter. The full program,
[`07b-named-and-default-arguments.sl`](../../examples/01-basics/07b-named-and-default-arguments.sl),
prints the three values first, followed by its aggregate and method examples.

## Pass a Function as a Value

Use a `Callable` parameter when the caller should choose the operation.
`Callable[int32, int32]` describes a function that takes one `int32` and
returns an `int32`.

```sigil
fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

let offset: int32 = 1
let captured: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
let captured_result: int32 = apply(captured)
```

The lambda has one expression as its body, on the line of its `=>`, or
on the next line inside brackets. It captures
`offset` from its surrounding scope, so `apply(captured)` evaluates `41 + 1` and
returns `42`. A body with statements needs a local function.

A lambda can leave out its types when the place that receives it declares them.
Without a declared type, write the parameter types; the return type is then the
type of the body:

```sigil
fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn main() -> None:
    print(apply(lambda value => value + 1))
    let half = lambda value: float64 => value * 0.5
    print(half(3.0))
```

This prints `42` and `1.5`. A body that does not fit the return type is a
compile-time error.

See [`07-functions.sl`](../../examples/01-basics/07-functions.sl) for named,
inline, and returned callables, and
[`07c-local-functions-captures-and-generics.sl`](../../examples/01-basics/07c-local-functions-captures-and-generics.sl)
for local and recursive functions. A local function can be generic, with the same
[bounds](../03-advanced/06-generics.md) as any other. It can call itself, and it
can be declared in another generic function.

A local function captures each value when it is created, so it cannot assign a
captured variable. It can assign a field of a captured object, and code outside
sees the change. A default can read the locals around the function, and keeps
its meaning when the caller has another variable with that name:

```sigil
class Counter:
    pub value: int32 = 0

fn main() -> None:
    let counter = Counter()
    let step = 5
    fn advance(by: int32 = step) -> None:
        counter.value += by
    fn twice(step: int32) -> None:
        advance()
        advance(step)
    twice(1)
    print(counter.value)
```

This prints `6`: `advance()` adds the `5` of `main`, not the `1` of `twice`.

### Methods as values

**Status: implemented.** See [SEP-086](../../proposals/086-methods-as-values.md).

A method without parentheses is a function that remembers its object:

```sigil
class Users:
    names: list[string]

    fn new(names: list[string]):
        self.names = names

    pub fn show(self, before: string) -> string:
        return `{before}{', '.join(self.names)}`

    pub static fn double(value: int32) -> int32:
        return 2 * value

fn run(answer: Callable[string, string]) -> string:
    return answer('Users: ')

fn main() -> Result[None, Error]:
    let users = Users(['Ana', 'Bia'])
    print(run(users.show))
    for value in [1, 2] |> transform(Users.double):
        print(value)
    return Ok(None)
```

This prints `Users: Ana, Bia`, `2`, and `4`. A static method is read on its class, and the methods
of the types of the language work too: `','.join`, `names.append`, `int32.parse`.

- The object is the one that the variable has at that moment. A later `users := ...` changes
  nothing.
- The function has the parameters of the method without `self`, and without the default values.
- A method with type parameters needs them written, `box.pair[bool]`, or a declared type for the
  variable.
- Inside of the class, `self.show` is an error, as a lambda with `self` is. The object would keep
  itself alive.

When you forget the `()`, the types find it: `print(user.name)` says ``Did you mean
`user.name()`?``. See
[`35-methods-as-values.sl`](../../examples/02-intermediate/35-methods-as-values.sl).

The [temperature monitor](../temperature-monitor.md#1-check-one-reading)
uses a named function to keep a comparison separate from the message it
triggers.

## Order of evaluation

**Status: implemented.** The parts of an expression run from left to right.
Each part gives the value that its variable holds at that moment, also when a
later part replaces the variable:

```sigil
let current: string = 'draft'

fn publish(version: int32) -> string:
    current := `version {version}`
    return current

fn change(before: string, after: string) -> string:
    return `{before} -> {after}`

print(change(current, publish(1)))  # draft -> version 1
print(change(publish(2), current))  # version 2 -> version 2
```

The same rule applies to the object of a method call, the parts of a
collection, a template and an operator, and across `await`. An omitted
argument runs its default after the written arguments. See
[`07d-evaluation-order.sl`](../../examples/01-basics/07d-evaluation-order.sl).

## Fixed tuple spread

**Status: implemented.** See [SEP-033](../../proposals/033-surface-ergonomics.md).
Use `...` to pass the elements of a fixed tuple as positional arguments:

```sigil
let arguments = (40, 2)
let result = scale(...arguments)
```

Arguments and spread operands evaluate once, from left to right. Fixed tuple
spread also supports constructors, methods, and supported built-ins. Dynamic
tuple spread is not supported.

Spread works across [effects](../04-expert/01-effects.md). Spread sources and
other arguments can suspend; they keep their left-to-right order and their
ownership across each `resume` and abort.

[Previous: Control flow](06-control-flow.md) | [Basics](README.md) | Next: [Built-ins](08-builtins.md)

Designed in: [SEP-007: Functions and Lambdas](../../proposals/007-functions.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md), [SEP-086: Methods as Values](../../proposals/086-methods-as-values.md), [SEP-124: Automatic Tail Recursion Elimination](../../proposals/124-automatic-tail-recursion-elimination.md).
