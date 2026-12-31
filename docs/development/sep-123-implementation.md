# SEP-123 implementation plan

Notes on how the native compiler implements
[SEP-123](../proposals/123-dependency-injection-and-managed-resources.md).
The SEP ships in one pull request. Until every phase is done, the compiler
refuses the missing forms with a diagnostic.

## Approach

A pass over the syntax tree of one module (`driver/injection_*.sl`) runs
before analysis. It checks the graph and writes ordinary functions, so the
analyzer and the code generator need no new node.

- `f` with `@inject` becomes a private body and a wrapper `f` with the
  projected signature.
- A resource provider `p` becomes `with_p(dependencies, body)`: setup, the
  call of `body(value)` at the place of `yield`, then the suffix. Release
  order is the reverse of the nesting. A failing suffix never replaces an
  error of the body.
- A call that names an injected parameter goes to a second wrapper for that
  set of names, which skips the overridden edges.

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

- Two copies of the provider statements share source positions. Annotations
  are keyed by position and name, so one provider gets one error type in a
  module.
- The loan check accepts only uses it can prove. Programs that the SEP
  allows are refused until the summaries of phase 5 exist.
- Phase 6 needs runtime work: the executor has no cleanup phase that is
  immune to cancellation.
- The reference compiler does not parse or run the new forms. The SEP
  examples stay out of `docs/examples/` until the reference is retired, or
  enter as strict xfails.

## Points that need a decision

1. Secondary errors: the SEP asks for a bounded diagnostic with provider,
   phase, location and error type. The compiler writes one line to stderr
   with `std.files.io.stderr`, so a program with a fallible resource links
   that module.
2. `Resource[T]` providers may not use `try` or `return`, even when they
   handle an error in a nested `match`. "Handled locally" could allow more.
3. A consumer and a provider may not declare user effects, and a program
   that declares any effect cannot use resources. The SEP says to reject
   unproven cases; a finer proof needs the effect analysis.
