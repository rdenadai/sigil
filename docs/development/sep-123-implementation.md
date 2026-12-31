# SEP-123 implementation plan

Notes on how the native compiler implements
[SEP-123](../proposals/123-dependency-injection-and-managed-resources.md).
The SEP ships in one pull request. Until every phase is done, the compiler
refuses the missing forms with a diagnostic.

## Approach

A pass over the syntax tree of each module (`driver/injection_*.sl`) runs
before analysis. It checks the graph and writes ordinary functions, so the
analyzer and the code generator need no new node.

- `f` with `@inject` becomes a private body and a wrapper `f` with the
  projected signature.
- A resource provider becomes one function per place that acquires it: setup,
  a direct call of the rest of the scope at the place of `yield`, then the
  suffix. Release order is the reverse of the nesting. A failing suffix never
  replaces an error of the body. No callable value is passed, because a
  `Callable` type does not take the effects of its argument.
- A call that names an injected parameter goes to a second wrapper for that
  set of names, which skips the overridden edges.

## Status

Done: phases 1 to 3, and providers across modules. Not done: phases 4 to 7.
The SEP is not delivered, so the branch must not be merged as SEP-123.

Also missing inside phases 1 to 3:

- Diagnostics have no code and no path of the escaped value.
- The loan check follows methods of a class of the module without parents,
  children or type parameters. It does not follow other classes or calls of
  other modules, and refuses a value kept by a record, a closure or a local.
- A provider is not stopped from handing off a value that a global also
  holds.
- `return Err(e)` in a provider needs `e` to have the error type of the
  consumer; only `try` converts.
- The second and later copies of a provider shift the column of their
  runtime errors by a multiple of 100000.
- Release failures, ASan of failed setup, optimized builds and overrides in
  pipes have no tests or only refusals.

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

- Each acquisition place copies the statements of its provider, which grows
  the code with the number of consumers.
- The loan check accepts only uses it can prove. Programs that the SEP
  allows are refused until the summaries of phase 5 exist.
- Phase 6 needs runtime work: the executor has no cleanup phase that is
  immune to cancellation.
- The reference compiler does not parse or run the new forms. The SEP
  examples stay out of `docs/examples/` until the reference is retired, or
  enter as strict xfails.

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
- Refused: overriding an imported function that has parameter defaults.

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
