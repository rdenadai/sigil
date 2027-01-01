---
sep: 022
status: implemented
proposed: 2026-09-11
approved: 2026-10-08
implemented: 2026-12-17
superseded-by:
categories: [type-system, verification]
depends-on: [007]
related: [023, 046]
---
# Algebraic Effects

> **Status:** implemented; synchronous handlers run natively with multi-shot
> ownership coverage.

**Guide:** [Algebraic Effects](../lang/04-expert/01-effects.md). **Example:** [`20-effects.sl`](../examples/04-expert/20-effects.sl).

## Overview

Effects declare named operations independently of their implementation. A
computation performs an operation; the nearest compatible handler intercepts
it, resumes the suspended computation, or aborts the whole `handle`.

## Syntax

Effect declarations are module-scoped.

Operations require an explicit return type, including `-> None`, and have no
bodies or parameter defaults. Their declarations end in `:` and a block
containing only `...` or `pass`. Function and method signatures state their
immediate effects after the return type:

```sigil
effect IO:
    fn read(prompt: string) -> string:
        ...
    fn write(text: string) -> None:
        ...

fn greet() -> None & {IO}:
    let name: string = perform IO.read('name?')
    perform IO.write(`hello, {name}`)

fn main() -> None:
    handle greet():
        effect IO.read(prompt) => resume 'mocked'
        effect IO.write(text) => resume None
```

The short clause resumes once or aborts immediately. For multi-shot handlers,
the same clause has a block. Each `resume value` returns the completed branch's
result to that block; `return` in the block sets the result of the `handle`:

```sigil
effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let total: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)  # 23
```

`resume value` must match the operation's return type, including explicit
`resume None`. Its own result has the handled computation's return type. In a
short clause, `=> resume value` means `return resume value`. `abort value` is
terminal: it exits the entire `handle` immediately and requires a value
compatible with the handled computation's return type. It cannot be followed
by another resume. `return abort value` means the same as `abort value`.
`return` inside a handler clause exits that clause, not the surrounding
function. A handler without a perform returns its computation's ordinary
result. A `handle` used as a statement discards that result.
The result converts as a call result does: a `handle` that ends in an `int32`
may be returned as `Option[int32]`, stored in a wider number, or passed as a
union, protocol or base class. A function with effects converts a value where it
returns, stores, or passes it, or resumes with it, exactly as any other function.
[`20e-effect-values.sl`](../examples/04-expert/20e-effect-values.sl) shows it.

## Semantics

Continuations are delimited by the `handle` and multi-shot: each `resume`
clones the suspended stack and locals as they were at `perform`, except a
[last resume](#the-last-resume), which continues the suspended computation
itself. The prefix before `perform` runs once; the suffix runs once per resume. Managed references
in each clone are retained and released independently. Heap objects reachable
through those references remain shared, so mutations and external side effects
from an earlier branch can be observed by later branches. A resumed branch
reinstalls the same handler (deep handling); an effect not matched there
propagates to the nearest outer compatible handler. Suspended frames cannot be
used after their handler's lifetime ends.

Inside an async Task, each `resume` clones the delimited continuation into
its own async branch, except a last resume, which goes on in the branch that
suspended. An `await` suspends and wakes that branch once; it does
not clone the branch on wake-up. The clause receives each completed branch's
result from its `resume`, and the original Task completes once when the
`handle` finishes. Branches retain their own frames and handler context until
completion or cancellation, following the same cleanup rules as synchronous
clones.

The body of a handler clause runs outside that handler: a `perform` in the
clause searches the next compatible outer handler, even for the operation the
clause handles. Only a resumed branch reinstalls the inner handler.

### The last resume

When the only `resume` on a path through a clause is the last step of that path,
nothing can use the suspended computation again. This `resume` continues the
computation itself and makes no copy, so each `finally` in it runs once, as in a
function without effects. The place of the `resume` in the source decides, not
what happens when the program runs:

| `resume` | Runs |
|---|---|
| `=> resume x` | the original |
| `return resume x` | the original |
| the value of a branch of a returned `match` or ternary | the original |
| any of these in a branch of an `if`, or in a `try` without a `finally`, also in its `catch` | the original |
| any of these when another `resume` may run before it, also in its own argument | a copy |
| in a loop, also as `return resume x` | a copy |
| in a `try` with a `finally`: the clause still has to run it | a copy |
| with its value used, as in `let r = resume x` or `return resume x + 1` | a copy |

Each path counts by itself: in a clause that returns `resume 1` from an `if`, and
after it resumes twice, the first path continues the original and the second one
makes two copies. A path without a `resume`, or with an `abort`, drops the original,
which also runs each `finally` once. A `resume` in a clause of a nested `handle`
belongs to that clause.

The rule does not change what a clause returns, or the handler that is active: the
computation runs under the same handler, and may perform again. A clause that performs an operation of
an outer handler before its last resume is part of what that handler suspends.
If the outer clause makes copies, each copy of the clause then continues its own copy
of the computation; if it does not, the original goes on through both.

A computation that performs in a loop and is always continued by a last resume runs in
constant memory, whatever the number of iterations.

The alternatives were:

- Count the resumes when the program runs, and copy only for a second one. The
  copy has to be made before the first `resume` runs, because that one changes the
  locals, so nothing is saved.
- Move also in a loop, when the `resume` is in a `return`. The reader then has to
  follow the loop to know how often a `finally` runs. This can be added later.
- Make a handler with one `resume` a separate kind, with a new keyword. Two kinds of
  handler are more to learn than one rule about the last step.

### Copies and cleanup

This section describes the resumes that copy, and dropped computations. The handler
retains the original suspended frame while it can still call `resume`. Each resumed
clone owns its own locals and runs its due `finally` and cleanup once when that
branch completes or is abandoned. On a normal handler return without a last resume,
the original frame is discarded: its due `finally` and cleanup also run once, even if other clones have already completed. For two completed
resumes through a `finally`, that `finally` therefore runs three times: once
per clone and once for the abandoned original. It sees shared heap state as
left by earlier branches. `abort` is terminal and discards the original plus
any still-active clones, running each frame's due cleanup exactly once.
This is the intended contract when a clause aborts after an outer clause has
already resumed: `finally` runs once per continuation copy. A resumed clone
that completed ran it when it completed; the abort runs it for each clone
still active and for the original frame.
[`20-effects.sl`](../examples/04-expert/20-effects.sl) shows the order.

A computation that suspends to an outer handler takes with it every inner
handler that it passes: the clauses that still have code to run, the original
frames that they retain, and the variables around the `handle` that the clauses
use. Each outer `resume` copies all of these, and only the heap objects stay
shared. The original is dropped after the copy is done, the newest frame first,
and runs its due `finally` blocks like any abandoned frame. An outer clause that
copies therefore leaves one more run of the `finally` of the handled
computation, and of each frame that an enclosing clause retains. An outer last resume
copies nothing, so a clause that forwards its operation, as in
`=> resume perform Outer.op()`, still runs each `finally` once.

Synchronous `finally` cleanup cannot suspend. A direct `perform` or a call
whose effective effects include a user-declared effect is rejected in a
`finally` block, even when an outer handler could handle it. Calls without
user effects, such as `print()`, remain valid. Declaring an effectful local function does not
execute its body; calling it from `finally` is rejected. Scheduling children
during async cleanup is specified separately by SEP-023.
In synchronous code, `Blocking` from `input()` or a transitive helper is not a
continuation suspension and remains permitted in `finally`.
`return` inside `finally` is also rejected, including in synchronous functions
without effects. Handler-clause `abort` is rejected there too: cleanup cannot
replace a resumed branch or abandoned frame result.
Loops over `Iterator[T]` are rejected inside `finally`: iteration can produce
`PipelineError`, which would otherwise replace the frame's result. Direct loops
over supported collections, ranges, and strings remain available.
`try` expressions inside `finally` require an exhaustive catch within cleanup;
an uncaught error cannot replace the frame's result either.

In an async context, a `handle` waits cooperatively for Tasks spawned under it
before leaving its scope; handlers therefore never outlive their lexical
boundary through a pending Task. On normal exit those children finish before
the original frame is discarded. Its due cleanup may spawn more children;
the handler stays live and waits for them too. On `abort`, existing children
are cancelled and unwound before the handler releases its frames; cleanup may
spawn further children, which are cancelled and joined as well. The handler
leaves only after all due frame cleanup has run and no children remain in its
scope, including children started by other children's cleanup. Waiting
suspends the current Task; it does not block the executor thread (SEP-023/040).
Completed branches are not undone by either handler return or `abort`.

If the Task executing a `handle` is cancelled, the handler cancels and joins
all children spawned under that scope, including those created during frame or
child cleanup, before releasing its frames. Native callbacks that still own
those frames finish before their final release. This uses the same lifetime
boundary as `abort`, without turning cancellation into an `Err`.

The analyzer resolves operation argument and result types, effect declarations,
handler bindings, duplicate clauses, and unreachable actions. It checks that
an effectful call or `perform` is covered by an active handler or declared in
the enclosing function's effect set. A direct `perform E.op` can be discharged
when that operation is covered. A call typed with effect `E` may perform any
operation declared by `E`; it is discharged only when the active handler stack
together covers every operation of `E`. Otherwise `E` remains in the enclosing
function's effect set, even if some operations are handled locally. A pure
function cannot silently call an effectful one. Unhandled user-declared effects
at a program entry point are static errors. Inferred `Blocking` is permitted
at a synchronous entry point, but cannot be discharged by a handler or used
in an async entry point. Effects are part of callable values, too:

```sigil
fn ask(prompt: string) -> string & {IO}:
    return perform IO.read(prompt)

let read_name: Callable[string, string] & {IO} = ask
```

The value names a declared effectful function, not an effect operation itself;
operations are invoked with `perform`. `Callable[P, R] & {E}` describes a
callable whose invocation may perform `E`. Assignments and indirect calls
preserve/check that set; effects are invariant across callable assignments, with one exception: a
function that never blocks fits a `Callable[P, R] & {Blocking}`, as it does for an overriding method.
Bare `Callable[P, R]` has no user effects and does not block. It can still
print or write module state; the empty clause `Callable[P, R] & {}` rules that
out too ([SEP-046](046-pure-functions.md)).
Lambdas may use the same suffix after their return annotation, for example
`lambda prompt: string -> string & {IO} => perform IO.read(prompt)`; local
functions are subject to the same rule. `IO` is an ordinary
user-declared effect name, not a compiler keyword or the `std.files.io` module.

`Blocking` is a compiler-owned effect name, not a keyword, builtin function,
or operation that can be declared with `effect`, invoked with `perform`, or
discharged by `handle`. The analyzer infers it from synchronous `input()` and
propagates it through direct calls, imported functions, recursion, generic
specializations, local functions, lambdas, and callable values. Synchronous
functions remain callable without spelling `& {Blocking}` in every source
declaration; their effective signatures retain the inferred effect so it
cannot be erased by assignment to a pure `Callable[P, R]`. A value may expose
it explicitly as `Callable[P, R] & {Blocking}`. If an explicit effect clause
also names user effects, the inferred `Blocking` joins that effect set.
`async fn` rejects any reachable `Blocking` effect, even through an indirect
callable. `print()` remains an
explicitly allowed synchronous operation that can itself block on stdout;
arbitrary foreign blocking calls are not analyzed until their own FFI contract
exists (SEP-038).

Lazy `transform` and `filter` retain callbacks for later pulls, but return
plain `Iterator[T]` with no effect set. Their callbacks must therefore be
effect-set pure when the adapter is created: user-declared effects and inferred
`Blocking` are rejected, including through imported or generic callables.
`print()` remains the documented exception. The eager `reduce` and `each`
terminals instead propagate their callback effects at the call site, so an
async caller cannot hide `Blocking` inside a terminal callback. Effect-bearing
iterators are outside this contract (SEP-029/041).

An overriding method's effective effects must be a subset of the inherited
method's effects, including inferred `Blocking`; a pure base method cannot
acquire a blocking override through dynamic dispatch. The same rule applies
to methods satisfying a protocol requirement: a pure protocol method cannot
gain effects through a witness. Check this after transitive inference and
generic specialization, so calls through base- or protocol-typed values keep
their declared effect upper bound (SEP-012/017).

In multiple inheritance, the concrete method selected by C3 must also stay
within the effect set of every same-name method exposed through a base type,
even when the derived class declares no override. Otherwise a base-typed call
could dispatch to an effect that its signature does not permit.

Default arguments are evaluated at the call when omitted. Their effective
effects join the call's effects, including when an omitted `super(...)` causes
the C3 constructor chain to evaluate a parent's default. Derived construction
cannot hide `Blocking` from an inherited default; a supplied argument does not
evaluate that default (SEP-007/012).

Defaults belong to the function declaration, not to the `Callable` type. A
call through a callable binding that may be reassigned must therefore pass
every argument, and the compiler rejects omitted defaults there by design. The
same holds for a qualified write on an imported callable member and for an
immutable alias of a reassigned binding. This keeps the immediate effects of
omitted defaults visible and never runs a stale target's defaults.

Class field initializers selected for the concrete layout after C3 and field
redeclarations run before the `new` body. Construction carries only those
initializers' effective effects: a replaced or removed inherited initializer
does not run, while a later assignment in `new` does not undo a selected
initializer's effects. An initializer that reaches `input()` therefore
prevents construction in async code (SEP-012).

Omitted record fields evaluate their defaults during construction. Their
effects join the record construction's effects; explicitly supplied fields
skip their defaults and their effects (SEP-016).

Decorator expressions and decorator application contribute effects when the
declaration executes: once during module initialization or each time a local
declaration is reached. A local decorator calling `input()` is invalid inside
async code even when the decorated function's body is pure. The decorated
name retains the effective effects of the returned Callable, which may differ
from the original function's effects; later calls must check that set
(SEP-014). A decorator whose parameter type does not declare `Blocking`
does not know that it wraps a blocking function, so the decorated name
keeps that effect. A user effect needs a handler, and the wrapper that such a
decorator returns does not ask its caller for one, so a parameter type that
lacks a user effect of the function is rejected (`E0384`). The decorator declares the effect in its
parameter type, and in its result type unless it handles the effect. Keeping
the effect on the name instead was considered; code generation could not call
the function through the decorator's type. The original parameter defaults remain attached to the decorated
name separately from the returned Callable's effects. When a decorated call
omits an argument, its default's immediate effects still run and must be
checked, even if the replacement Callable is pure; an explicit argument skips
them. Passing the decorated name through an alias or `Callable` cannot erase
those conditional default effects.

String interpolation of a concrete class value invokes its `to_string()`
method. The template propagates that method's effective effects just like an
explicit call, rejecting `Blocking` inside async code. An effectful concrete
`to_string()` may be interpolated where its effects are allowed, but it does
not satisfy the compiler-owned pure `Stringable` protocol (SEP-005/017).

In this version an `async fn` and its `Task[T]` carry no user effect set
(SEP-023). The parser reads `async fn f() -> T & {E}` and `Task[T] & {E}`, and
the analyzer rejects both when the set is non-empty. An async body may use
`handle` and `perform` when every performed effect is discharged inside that
body. A synchronous factory `fn make() -> Task[T] & {IO}` performs `IO` when
the function runs, before the Task exists. Scheduling and asynchronous I/O are
specified by SEP-023 and SEP-040, not this SEP.

Omitted defaults of an `async fn` remain call-time work. Their effects are
checked when creating the Task, even if it is never scheduled; an explicit
argument skips its default. Assignments, imports, and `Callable` values must
preserve those immediate default effects so an indirect call cannot erase
`Blocking`.

### Computations

The computation of a `handle` is an expression, which may have several calls and
operations: `handle total(1) + perform Prices.of('tea'):`. It is suspended and
resumed as a function of its own is. Two expressions leave the function around the
`handle`, so they cannot stand there. The analyzer reports `E0430` at them:

- `resume`, in a clause that has another `handle` inside.
- `try`, when the computation suspends and is more than one call. In
  `handle load(try parse(line)):` the `try` runs before the call, and in a
  computation without effects it is an ordinary `try`: both are valid.

A `let` before the statement avoids the error, as in
[`20f-effect-places.sl`](../examples/04-expert/20f-effect-places.sl):

```sigil
let port: int32 = try parse(line)
let used: int32 = handle open(port) + perform Ports.offset():
    effect Ports.offset() => resume 100
```

## Status

The canonical [`20-effects.sl`](../examples/04-expert/20-effects.sl) runs
natively. Native and ASan tests cover multi-shot frames, nested handlers,
`finally`, dynamic `Callable` and method dispatch, constructors and defaults,
managed collections, and `Option`, `Callable`, and protocol operation results,
including generic protocol witnesses. Synchronous `try/catch` inside a loop in
`finally` runs on each clone and on original-frame disposal.
One-shot frame park/wake hooks are available for
SEP-023. A `try/catch` around a performed `Result` in an effectful function
is covered by [`20b-effects-result-catch.sl`](../examples/04-expert/20b-effects-result-catch.sl).
A `try` may be an operand beside a `perform`, and may appear in a branch, a loop,
or a condition; its error reaches the enclosing `catch`.
A handler clause is compiled as a function with effects in which `resume` is one
more operation, so it accepts the statements and expressions that such a function
does: loops with `break` and `continue`, `match`, `try/catch/finally`, local
functions, nested handlers, and `resume` inside a larger expression. The program
[`20d-effect-clauses.sl`](../examples/04-expert/20d-effect-clauses.sl) shows it.
As in a function, a `try` in a clause needs a `Result`: the handle result must be
one, and a `try` that no `catch` of the clause takes ends the clause with its error.
The computation may be any expression, such as `handle f(perform E.read()):`.
The computation and the clauses read and write the variables of the function
around the `handle` in place, so each sees what the other assigned. A second
`resume` starts from the same suspended computation, but from the current values
of these variables: only the state inside the computation is copied. When an
outer clause resumes a computation that contains the whole `handle`, that copy
has its own variables too.
The synchronous effects gate covers types with a supported clone-safe native
value ABI; a value type without one is rejected at compile time. A handler keeps its pending resumes on the heap, so a long loop may
use `finally`, call other functions, forward operations, and suspend without
exhausting the native stack. Iterations of an effectful loop that do not
perform run in place, so 200,000 quiet iterations complete. A clause loop that
resumes while the computation itself loops also waits on the heap, whether the
resume is at the top level of its body, inside a branch, or in a loop whose
condition calls an effectful function.
A `perform` may appear in a ternary branch, a string template interpolation,
either operand of `and` and `or`, and a loop condition, with the usual
evaluation order and short-circuiting. Effectful loops may iterate lists of
tuples or records, a `handle` may be an operand inside an effectful function,
an effectful local lambda body may perform anywhere in its expression, and
clause locals may wrap a record or class in an `Option`.
A function with effects may declare local functions, with or without effects of
their own; a local function keeps the values it captured while its caller is
suspended.
A method call may suspend in its receiver, in an argument, in an omitted
default, and in the method itself, each with effects of its own. It may stand
wherever an expression may: `(perform E.read()).len()`,
`self.store.save(perform E.read())`, and `resume t.get()` in a clause, or the
guard of a `match` arm. The receiver, or the variable with the closure to call,
is read before the arguments, as in code without effects: a handler that
replaces it while an argument waits does not change the call.
A `handle` may also be a statement of its own, which drops its value. A call
may be one too, also of a variable that holds a closure or behind `?.`. A chained
comparison, a map literal, the bounds of a range and both sides of `??` may
perform, and the value of `??` converts to the type that its place expects.
An assignment that performs also gives its value, as in
`return self.total := perform E.read()` and `if (count += perform E.read()) > 3:`;
an `abort` leaves its target as it was.
`let x = o?.m()` keeps an `Option[None]` when `m` returns `None`, which tells
whether the method ran.

The parts of a junction may perform too, in every place where a junction may stand.
A function with effects does not run once for each member: see
[SEP-019](019-junctions.md#effects).

The compiler also checks that each effect
that leaves a function is one that the function declares, so a form that the
lowering gets wrong is an error with a line, not a program that stops.

A clause that runs code after its `resume` stays suspended until the rest of the
computation ends. When such a clause also performs an operation of an outer
handler, each outer `resume` copies all the clauses that are waiting. A loop that
does this at each iteration therefore costs time and memory that grow with the
square of its length when the outer clause copies: 2,000 iterations use about 820 MB. A clause that returns
its `resume`, or that does not forward, does not have this cost.
Operation arguments and results may be unions of any members with a native
union layout: scalars, `complex`, `string`, collections, records, generic
records, tuples, options, and classes. These unions pass through `perform`,
`resume`, `return`, and `abort`, clause locals and branches, effectful loops
over lists of them, clause loops, and multi-shot clones. A request that the clause has finished with, because it
returned a copy, runs its `finally` when its resume completes or when the
handler suspends to an outer handler, whichever comes first. A clause with code
left to run keeps its request until that code completes.
Calls through callable bindings that may be reassigned require explicit
arguments by design, because defaults belong to the declaration and not to the
`Callable` type; see Semantics. Operations
and returns support `complex` and unions, including nested `Option`,
`Result`, tuple, and record payloads, using clone-safe CPS representations.
A failing iterator inside a handler clause
releases the values owned by that clause before the error propagates. Async Task integration belongs to SEP-023.

## Edge Cases

- Effects can be named in function/method signatures and callable
  annotations. They do not make `IO` or `Task` lexer keywords.
- Effect declarations are monomorphic in this SEP. Parameterized effect names
  would require their own matching and handler-instantiation rules.
- `Blocking` is reserved in the effect namespace for the compiler. A source
  declaration `effect Blocking:` and `perform Blocking.operation()` are errors.
- `perform` always uses a qualified operation such as `IO.read(value)`. An
  operation can therefore have the name of a builtin type, as in
  `Draw.int32(low, high)` ([SEP-054](054-property-based-testing.md)).
- An unmatched operation propagates to an outer handler. With no compatible
  handler or declared effect at the boundary, analysis rejects the program.
- `resume` and `abort` outside a handler clause are errors. Every path through
  a nonterminal handler block must return a compatible handle result.
- Multi-shot does not imply parallel execution; branches run sequentially
  unless a future Task scheduler explicitly interleaves them.
- `spawn` is only valid while an async executor is running. A Task scheduled
  under a handler completes or is cancelled before that handler returns.
- Leaving a handler without any `resume` still discards its suspended frame and
  runs due `finally`; dropping a continuation is not merely freeing its bytes.

A handled computation may call a function value that it did not write itself,
such as an argument, a result, a list element or a field. The native compiler
refuses such a call, when the handler needs suspended frames and a value of the
same type is one of these: a function of another module, a generic or
asynchronous function, a generator, a lambda or local function inside a generic
function, a lambda whose body is `try`, an overridden method or a function with
a precondition ([issue #812](https://git.rdenadai.dev/rdenadai/sigil/issues/812)).

## See Also

- [Functions](007-functions.md)
- [Match](015-match.md) for consuming effect-produced values.
- [Try and Result](018-result-and-try.md)
- [Regions and cleanup](024-regions.md)
- [Async and Await](023-async-await.md)
- [Concurrent Executor and Async I/O](040-concurrent-executor-and-async-io.md)

## Revision history

### Update — 2026-12-28

- Classified effects under type checking and verification. Linked purity and
  asynchronous execution.

### Update — 2027-01-01

- The native compiler runs function values from arguments, results, list
  elements, fields and later writes inside handled computations, as the Python
  reference does (#812). Recorded the calls that it still refuses.
