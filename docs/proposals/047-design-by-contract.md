---
sep: 047
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [verification]
depends-on: [046]
related: [048, 055]
---

# Design by Contract

> **Status:** implemented. Builds on [SEP-046](046-pure-functions.md).

**Guide:** [Contracts](../lang/04-expert/14-contracts.md). **Example:** [`30-contracts.sl`](../examples/04-expert/30-contracts.sl).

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
corpus uses it as a local name. `ensures` on a function returning `None`
cannot use `result`. A function that has an `ensures` cannot have a parameter
named `result`: a reader could not tell which of the two a clause means.

Each clause takes one boolean expression. Several clauses of the same kind
are joined with `and`, in source order. Chained comparisons
([SEP-032](032-chained-comparisons.md)) work as everywhere else.

An optional message follows a comma:

```sigil
requires amount > 0, 'amount must be positive'
```

The grammar is in `src/parser/sigil.ebnf` (`contract_clause` and
`invariant_clause`). A function needs a statement after its clauses. An
abstract method has its clauses before `pass` or `...`.

## Semantics

### Predicates

Every clause expression must be pure in the sense of SEP-046: its effective
effect set is empty. It may call pure functions, read parameters, read
`result` (in `ensures`), read record fields (in `invariant`), and use any
operator. It cannot print, write module state, perform a user effect, or
call `input()`.

A clause only reads values. An assignment in it (`:=`, `+=`, `++`) is an error
(`E0392`), also when the variable is local or a parameter: a program must do the
same with and without its clauses. This holds for functions, methods, records and
loops. An `assert` is a statement of the body, and may assign.

A clause that traps while it is evaluated (for example, division by zero in
the predicate) traps as the program would. The message then ends with the
clause that was being checked:

```text
Runtime error: division by zero
  --> main.sl:2:20
inside contract: requires total // people > 0
  --> main.sl:2:5
```

Purity is absolute: no marker makes a clause accept an impure function.

### When clauses run

- `requires` runs after the arguments are bound, including defaults, and
  before the body.
- Clauses of one kind run in source order, and the first false one stops the
  program. The clauses of a base method run before those of its override.
- `ensures` runs on every normal return, after the frame's `finally` blocks,
  because it checks what the caller gets. A `try` that returns an `Err`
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

In `ensures`, a parameter names the value that the caller gave, also when the
body assigns another value to the parameter. An object, list, or map that the
body changed in place shows its new state, since the parameter still names that
same object. The value at entry of such an object is not available; `old(...)`
is future work.

A clause does not narrow types: a `requires` that is only true for one member of
a union leaves the parameter a union in the body.

### Violations

A failed clause traps, like a failed `assert` ([SEP-037](037-test-runner.md)),
and prints the clause's source text, its location, and who broke it:

```text
contract violated: requires low <= high
  --> math.sl:2:5
  caller: main.sl:14:12
  blame: caller
```

`requires` blames the caller, and `ensures` blames the function (`blame:
function`, without a `caller` line). An `invariant` shows the literal:

```text
contract violated: invariant balance >= 0: an account has no debt
  --> bank.sl:4:5
  literal: main.sl:9:12
  blame: record literal
```

The `caller` line is left out when the call does not name the function: a call
of a function value, a call through a protocol, a call from C, or a constructor
that a derived class runs without `super(...)`. The program ends with
`abort()`, like a failed `assert`. In a worker
([SEP-045](045-workers-and-isolates.md)) only the worker ends, with the same
message in the `Err` of `join`.

The test runner reports a contract violation
in a test exactly like an assertion failure.

### Classes, methods, and protocols

- Methods of classes may use `requires` and `ensures`. So may static, abstract,
  and generic methods.
- An override keeps the base method's contract. It may add `ensures`
  clauses (a stronger promise) but not `requires` clauses: a caller that
  holds a base reference cannot know about a stronger precondition. This is
  the usual substitution rule, and the analyzer enforces it.
- With several bases, the ones that declare the method must have the same
  `requires`. A class that takes the method of one base unchanged must not lose
  an `ensures` of another; it then has to override the method.
- A constructor takes `requires`, which runs before `super(...)` and cannot use
  `self`. Each constructor of a chain checks its own. It takes no `ensures`, which would be a
  class invariant for one moment only.
- `invariant` is allowed on records only. A class invariant is
  routinely broken in the middle of a method that updates two fields, so it
  needs a rule for when it must hold (method boundaries, public methods only,
  reentrant calls). That design is deferred. The variants of an `enum` and a
  [`@repr(C)`](038-ffi.md) record take none either: C code can build such a
  record without a check.
- Protocol method contracts are deferred; a witness would have to satisfy
  them, which needs the same substitution rule across structural conformance.
  A call through a protocol still checks the contract of the method that runs.

### Function values, lambdas, `main`, and C

The function checks its own contract, so the check also runs when the function
is called through a value, through a decorator, or from C (`export extern 'C'`).
The type of a function value does not mention the contract. A lambda takes no
clauses, because it has no block. `main` takes none, because it has no caller.

### Linear and affine values

A clause only reads, so it never finishes a [linear](025-linear-types.md) value.
In the `ensures` of a `@finishes` function the parameter is the finished object,
which a clause can still read.

### Async functions and generators

`async fn` and generators ([SEP-041](041-generators-and-yield.md)) may use
`requires`, checked when the call creates the Task or iterator. `ensures` on
them is rejected: their result is produced later, in pieces or on
another branch.

### Cost

Each clause is one evaluation of a pure expression at a call boundary. Checks
are on in every build mode, including `--optimize`. Only a proof
([SEP-055](055-static-verification.md)) removes a check.

## Static discharge

Even without SEP-055, the analyzer reports a clause that it can decide with
constant folding: `requires` violated at a call with literal arguments is a
compile error, and a clause that is constant `true` is dropped. This uses the
existing constant folder only, not a general evaluator: literals, comparisons,
`and`, `or`, `not`, a minus sign, `%` and `//` of numbers that are not
negative, the length of a string, and `in` and `not in` with a literal list or set, a
range, or a string. The name of a constant has its value: a number, `bool` or `string`, of the
module or imported. A function inside another one reads the names of that
function, so there only its literals are known. The same holds for the `invariant` of a
record literal.

| Code | Reported for |
|---|---|
| `E0400` | a clause in a place, or with a meaning, that is not allowed |
| `E0401` | constant values in a call or a record literal that break a contract |
| `E0300` | a clause that is not a `bool` |
| `E0390` to `E0392` | a clause that is not pure, with the codes of SEP-046; an assignment in a clause is `E0392` |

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

## How it is compiled

The analyzer turns each contract into ordinary functions before it checks
types, so generics, imports, effects, and purity need no rules of their own. A
function with an `ensures` keeps its name and becomes a wrapper: it runs the
`requires` checks, calls a hidden function that has the body, and checks the
result. That is why early returns, `finally`, and every resumed copy of a
handler are covered. A function with only `requires` gets the checks as its first
statements. A record with invariants gets one hidden function that takes the new
value, checks it, and returns it.

## Future work

1. `old(expr)` in `ensures`, to read the value of a changed object at entry.
2. Class invariants and protocol contracts, each in its own SEP.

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

## Decisions

- No `old(expr)` now: records are immutable and the parameters of a pure function
  are read-only, so most contracts do not need it.
- Purity is absolute; there is no "trusted" marker.
- `ensures` runs after `finally`. An earlier text of this SEP ran it before. A
  `finally` can still change an object that the clause reads, and the caller
  sees that change; also, the cleanup is done when a false `ensures` stops the
  program.
- A parameter named `result` together with `ensures` is an error, not a warning.

## Status

Implemented: `requires` and `ensures` on functions, methods, and constructors,
`invariant` on records, runtime checks with blame, and the compile-time errors
for constant values.

## See also

- [Pure Functions](046-pure-functions.md)
- [Refinement Types](048-refinement-types.md)
- [Static Verification](055-static-verification.md)
- [Records](016-records.md)
- [Built-in Test Runner](037-test-runner.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked contract expressions to purity, refinement types and static verification.
