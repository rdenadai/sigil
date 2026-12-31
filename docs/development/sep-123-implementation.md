# SEP-123 implementation plan

Notes on how the native compiler implements
[SEP-123](../proposals/123-dependency-injection-and-managed-resources.md).
The SEP ships in one pull request.

## Approach

A pass over the syntax tree of each module (`driver/injection_*.sl`) runs
before analysis. It checks the graph and writes ordinary functions, so the
analyzer and the code generator need no new node.

- `f` with `@inject` becomes a private body and a wrapper `f` with the
  projected signature.
- A resource provider becomes a function that takes the rest of the scope and
  calls it at the place of `yield`, then runs the suffix. Release order is the
  reverse of the nesting. A failing suffix never replaces an error of the
  body.
- A call that names an injected parameter goes to a second wrapper for that
  set of names, which skips the overridden edges.

## Status

All phases are in the native compiler: the synchronous and asynchronous forms,
providers across modules, loan checks, the secondary failure policy, the
cancellation barrier and the diagnostic codes.

These stay refused, each with a diagnostic:

- `try:` with `catch` directly in a `Resource[T]` provider. This is a language
  rule: Sigil allows `catch` only in a function that returns `Result`.
- Every use of a resource that the loan check cannot prove, for example a
  method of a class that has parents or type parameters. The SEP requires the
  rejection.

## Tests as targets

A decorated `test` becomes a test whose parameters are the generated ones. Its
body is a local function, so only a test binary has it, and the providers are
acquired around it. An error of a provider goes to the runtime of the test
binary (`runtime/testing/scopes.c`) instead of a `Result`.

Each Task keeps the providers that it is inside, so a failure names the phase
of its own Task. The release Task of a failed assertion runs from where the
assertion is, which can be the fiber of a generator, so the executor is run
there instead of suspending. A release that waits for a stopped Task is
reported as incomplete when nothing else can run; if it waits on a timer or on
input, the limit of the runner ends it.

A failed assertion does not unwind. Each scope gives the runtime a closure of
its release, and `assert` runs them, newest first, from inside the failing
call, while every frame below it is alive. In a Task, the release Task runs on
the executor, and the Tasks that the test body started are not resumed. They
cannot use a released value, but they are not joined. The process then aborts
as before. Outside a test binary these hooks compile to nothing.

The child writes what happened to the file that `SIGIL_TEST_RECORD` names.
A record that was opened and not closed means that a release did not happen.

Left to SEP-122: `conftest.sl`, and table rows and explicit cases, which get a
graph per run when they exist.

## Cancellation

The body of an asynchronous scope and its release are Tasks of their own.
`sigil_task_drain` returns only when such a Task has ended and cancels it
first when the scope is cancelled. The release runs in a shielded region,
where a cancel is recorded but not delivered, and its Task joins no group.
The await that follows the region delivers the cancel.

An `await` in a provider setup uses `sigil_task_acquire`. A cancel cancels the
acquisition and waits for it to end. An acquisition that ends with a value
hands it over, the body does not start and the release runs. So a value that
an `await` acquired and an `await` releases must reach `yield` before another
`await`, `try` or `return`. The check does not follow the value: when the
release awaits, the first `await` of the setup counts as the acquisition.

The scope returns its outcome from the shielded region. The caller reports a
body, setup or release error that the pending cancel is about to drop, and
the await of the scope then delivers the cancel.

A loan can go to an
`async` function only in a direct `await`, and only if that function has no
`finally`, so a cancelled Task runs no code that uses the loan.

## Phases

| Phase | Change | Verification |
| --- | --- | --- |
| 1 | Grammar, attribute parsing, provider classification, graph checks | `tests/frontend/test_native_injection.py`: diagnostics |
| 2 | Synchronous lowering, overrides, release and error policy | Same file: stdout of the SEP examples, plain and optimized |
| 3 | Loan checks, rejection by default | Rejected leaks, accepted detached copies |
| 4 | Imported providers and overrides across modules | Module tests |
| 5 | User class resources, summaries across imports | Escape tests |
| 6 | Async providers, cancellation barrier in the executor (SEP-040, SEP-093) | State machine tests under controlled races, ASan |
| 7 | Guide, examples, editor, `Result` payload drop and leak tests, measurements | Docs checks, ASan |

## Risks

- A provider is compiled once, but each consumer has its own scope functions,
  which grows the code with the number of consumers.
- The loan check accepts only the uses that it can prove, so it refuses some
  programs that the contract allows.

## Providers across modules

Each module is lowered after the modules that it imports, and publishes its
providers (`ModuleInjection`). Provider code is compiled once, in its own
module, so names resolve where the provider is written and trap positions are
its own. No body is copied into a consumer.

- A resource provider `p` becomes `.inject.<module>.p.with(deps, body)`: setup,
  `body(value)` at the place of `yield`, then the release. A fallible one also
  takes `succeeded(outcome)` and returns `Result[R, E]`.
- The consumer passes the rest of its scope as a local function. The analyzer
  counts the effects of such a function at the call that passes it, because
  the provider calls it once before it returns.
- A module exports, under hidden names, only the providers, bodies and value
  types that its exported functions reach. Private providers stay unreachable
  by name from source.
- The identity of a provider is (module, function), so two import aliases are
  one node of the graph.
- An override of an imported function adds its wrapper to the module that
  declares the function, where the defaults and the providers resolve.



## Decisions

Taken by the user on 2026-12-31. All belong to the one pull request.

1. A secondary error writes one line to stderr with `std.files.io.stderr`,
   so a program with a fallible resource links that module.
2. A `Resource[T]` provider may use `try` and `return` when the error is
   handled locally, for example in a nested match. Today a nested function
   with its own `Result` may use both, and `try` outside one is left to the
   type check, which refuses an error that leaves the provider. Sigil allows
   `catch` only in a function that returns a `Result`, so `try:` with `catch`
   directly in a `Resource[T]` provider is still refused. A bare `return` in
   the provider itself stays refused: the SEP forbids success returns.
3. Resources are not refused because a program declares effects. Only an
   effect that crosses a resource scope is refused. Sigil requires an
   effect that is not handled to appear in the signature, so the check reads
   the signatures of the consumer and of its providers. An effect handled
   inside one of them is accepted.
