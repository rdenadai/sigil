---
sep: 047
status: proposed
proposed: 2026-12-19
approved:
implemented:
superseded-by:
---

# Design by Contract

> **Status:** proposed. Design only; nothing is implemented. All syntax on
> this page is proposed. Builds on [SEP-046](046-pure-functions.md).

## Motivation

Function signatures say what types a function takes and returns, but not
which values. `clamp(x, low, high)` is meaningless when `low > high`, and a
caller relies on the result lying between the bounds. Today that knowledge
lives in comments, or in `assert` statements scattered through the body,
which:

- do not appear at the declaration, where a reader or an editor looks;
- cannot name the returned value without restructuring every `return`;
- are indistinguishable from internal sanity checks, so a failure does not
  say whether the caller or the callee broke the agreement.

Contracts put that agreement at the declaration: `requires` for what the
caller must guarantee, `ensures` for what the function guarantees back, and
`invariant` for what every value of a record type satisfies.

Contracts are complete with runtime checking alone: a violation traps with a
message that names the clause and who broke it, like `assert` does today.
The optional verification track ([SEP-055](055-static-verification.md))
turns the same clauses into proof obligations and removes the checks it can
prove.

## Syntax

Contract clauses are the first lines of a function body, before any other
statement:

```sigil
pure fn clamp(x: int64, low: int64, high: int64) -> int64:
    requires low <= high
    ensures low <= result <= high
    return min(max(x, low), high)

fn withdraw(account: Account, amount: int64) -> Account:
    requires amount > 0
    requires amount <= account.balance
    ensures result.balance == account.balance - amount
    return Account { balance: account.balance - amount }
```

A record declares invariants after its fields:

```sigil
record Account:
    balance: int64
    invariant balance >= 0

record Span:
    low: int32
    high: int32
    invariant low <= high
```

`requires`, `ensures`, and `invariant` are contextual keywords. They start a
clause only as the first word of a line in the positions above. Elsewhere
they are ordinary identifiers.

`result` is a contextual name inside `ensures` only. It is the returned
value. Everywhere else `result` stays an ordinary identifier; the examples
corpus uses it as a local name. A parameter or local named `result` is
shadowed inside `ensures`; the analyzer reports a warning when that happens.
`ensures` on a function returning `None` cannot use `result`.

Each clause takes one boolean expression. Several clauses of the same kind
are joined with `and`, in source order. Chained comparisons
([SEP-032](032-chained-comparisons.md)) work as everywhere else.

An optional message follows a comma:

```sigil
requires amount > 0, 'amount must be positive'
```

Grammar additions in `src/parser/sigil.ebnf`:

```ebnf
contract_clause = ( "requires" | "ensures" ), expression, [ comma, string ], newline;
block_with_contracts = indent, { contract_clause }, { statement }, dedent;
record_block = indent, { record_field }, { invariant_clause }, dedent;
invariant_clause = "invariant", expression, [ comma, string ], newline;
```

## Semantics

### Predicates

Every clause expression must be pure in the sense of SEP-046: its effective
effect set is empty. It may call pure functions, read parameters, read
`result` (in `ensures`), read record fields (in `invariant`), and use any
operator. It cannot print, write module state, perform a user effect, or
call `input()`.

A clause that traps while it is evaluated (for example, division by zero in
the predicate) traps as the program would; the message says the trap
happened inside a contract.

### When clauses run

- `requires` runs after the arguments are bound, including defaults, and
  before the body.
- `ensures` runs on every normal return, after the return value is computed
  and before the frame's `finally` blocks run. A `try` that returns an `Err`
  early is a normal return: `result` is that `Err`.
- A trap, a failed `assert`, or a handler `abort` that discards the frame
  ([SEP-022](022-effects.md)) is not a return; `ensures` does not run.
- Under multi-shot handlers, every resumed clone that returns checks
  `ensures` once.
- `invariant` runs on every construction of the record: a literal, a record
  spread ([SEP-033](033-surface-ergonomics.md)), and a generic
  specialization's construction. Records are immutable
  ([SEP-016](016-records.md)), so construction is the only point at which a
  record value can come into existence; no later check is needed.

In `ensures`, a parameter names its value at return. Because a pure
function's parameters are read-only (SEP-046), this equals the value at
entry for pure functions. For impure functions that mutate a parameter, the
difference matters; `old(...)` is an open question.

### Violations

A failed clause traps, like a failed `assert` ([SEP-037](037-test-runner.md)),
and prints the clause's source text, its location, and who broke it:

```text
contract violated: requires low <= high
  --> math.sl:2:5
  caller: main.sl:14:12
  blame: caller
```

`requires` blames the call site, `ensures` and `invariant` blame the
function or construction site. The test runner reports a contract violation
in a test exactly like an assertion failure.

### Classes, methods, and protocols

- Methods of classes may use `requires` and `ensures`.
- An override keeps the base method's contract. It may add `ensures`
  clauses (a stronger promise) but not `requires` clauses: a caller that
  holds a base reference cannot know about a stronger precondition. This is
  the usual substitution rule, and the analyzer enforces it.
- `invariant` is allowed on records only in v1. A class invariant is
  routinely broken in the middle of a method that updates two fields, so it
  needs a rule for when it must hold (method boundaries, public methods only,
  reentrant calls). That design is deferred.
- Protocol method contracts are deferred; a witness would have to satisfy
  them, which needs the same substitution rule across structural conformance.

### Async functions and generators

`async fn` and generators ([SEP-041](041-generators-and-yield.md)) may use
`requires`, checked when the call creates the Task or iterator. `ensures` on
them is rejected in v1: their result is produced later, in pieces or on
another branch.

### Cost

Each clause is one evaluation of a pure expression at a call boundary. Checks
are on in every build mode in v1, including `--optimize`; see open questions.

## Static discharge

Even without SEP-055, the analyzer reports a clause that it can decide with
constant folding: `requires` violated at a call with literal arguments is a
compile error, and a clause that is constant `true` is dropped. This uses the
existing constant folder only, not a general evaluator.

With SEP-055, each clause becomes a proof obligation:

- `requires` of a callee is an obligation at each call site, under the
  facts known there.
- `ensures` is an obligation on every return path of the body, assuming the
  function's own `requires`.
- `invariant` is an obligation at each construction, and an assumption
  wherever a record value is read.
- Inside the body, `requires` is an assumption; after a call, the callee's
  `ensures` is an assumption.

A proven obligation removes its runtime check. An unproven one keeps it, is
reported as a warning under `--verify`, or is an error in strict mode.

## Dependencies

- [SEP-046](046-pure-functions.md): purity of clause expressions. Required.
- [SEP-016](016-records.md): record construction points for invariants.
- [SEP-012](012-classes.md) and [SEP-017](017-protocols.md): overrides and
  witnesses for the substitution rule.

Optional: [SEP-055](055-static-verification.md). Runtime-checked contracts
are a complete end state. SEP-055 proves clauses statically and removes the
checks it proves. Neither the solver nor termination checking is a
prerequisite of this SEP.

Depended on by [SEP-048](048-refinement-types.md), which reuses the check,
trap, and message machinery.

## Phasing

1. **MVP:** `requires` and `ensures` on functions and methods, `result`,
   record `invariant`, runtime checks with blame messages, purity check of
   clauses, override rule.
2. Constant-folding discharge of literal call sites.
3. `old(...)` for impure functions, if wanted (open question).
4. Class invariants and protocol contracts, each in its own SEP.

## Alternatives considered

- **Contracts in the signature line** (`fn f(x) -> T requires x > 0:`).
  Rejected: long predicates make the signature unreadable, and the body
  position mirrors where docstrings sit in other languages.
- **Contracts as decorators** (`@requires(lambda x: x > 0)`). Rejected:
  `result` and parameter names need special scoping that a lambda cannot
  express, and decorators run once at declaration ([SEP-014](014-decorators.md)),
  not per call.
- **Only `assert`.** Rejected: no blame, no position for `result`, nothing for
  tools or the solver to read.
- **Class invariants in v1.** Rejected for now; see above.

## Open questions

- Under `--optimize` (today experimental `-O3`), are unproven runtime checks
  kept, removed, or controlled by a flag (`--contracts=on|off|requires`)?
  Keeping them is safe; removing them makes contract violations undefined.
- Add `old(expr)` in `ensures` to read a value at entry, for impure
  functions that mutate parameters?
- Should a clause be allowed to call an impure function under a "trusted"
  marker, or is purity absolute?
- Diagnostic codes for violations caught at compile time.

## Status

Proposed. No compiler stage implements contract clauses.

## See also

- [Pure Functions](046-pure-functions.md)
- [Refinement Types](048-refinement-types.md)
- [Static Verification](055-static-verification.md)
- [Records](016-records.md)
- [Built-in Test Runner](037-test-runner.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
