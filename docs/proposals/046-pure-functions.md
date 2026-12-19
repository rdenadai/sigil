---
sep: 046
status: proposed
proposed: 2026-12-19
approved:
implemented:
superseded-by:
---

# Pure Functions

> **Status:** proposed. Design only; nothing is implemented. All syntax on
> this page is proposed. Extends the effect system of
> [SEP-022](022-effects.md).

## Motivation

Contracts ([SEP-047](047-design-by-contract.md)), refinement predicates
([SEP-048](048-refinement-types.md)), and compile-time execution
([SEP-051](051-compile-time-execution.md)) all need functions whose result
depends only on their arguments, and which leave no trace when they run. A
contract that prints, or a predicate that bumps a counter, changes the program
depending on whether the check runs. A compile-time call that writes a global
has nowhere to write it.

Sigil already has most of this. SEP-022 makes a function without an effect
clause "effect-set pure": it cannot perform a user-declared effect, and the
analyzer infers the compiler-owned `Blocking` effect from `input()` and
propagates it through direct calls, callables, protocols, generics, and
lambdas. What the effect set does not track today:

1. `print()`. SEP-022 and SEP-029 name it as the documented exception: it may
   run in a lazy `transform` callback, in `finally`, and in any function
   without an effect clause.
2. Writes to module-level bindings. A function can reassign a module `let`
   or mutate a module-level list, and still has an empty effect set.
3. Mutation of values the caller can see. A function that receives a
   `list[int32]` can `append` to it, and the caller observes the change.

This was checked on `main`: a function that does all three passes
`--check` with no effect clause.

This SEP closes those three gaps so that "pure" can be stated, checked, and
relied on. It is useful on its own: purity is checked by the analyzer with no
solver. The optional verification track
([SEP-055](055-static-verification.md)) uses pure functions as its
specification language, in the spirit of Dafny, Liquid Haskell, and Rattle.

## Syntax

A function or method declares purity with the contextual modifier `pure`:

```sigil
pure fn square(x: int64) -> int64:
    return x * x

pure fn total(values: list[int64]) -> int64:
    let sum: int64 = 0          # local mutation is allowed
    for value in values:
        sum += value
    return sum
```

`pure` is contextual, like `test` in [SEP-037](037-test-runner.md): it is a
modifier only directly before `fn`, `function`, or `async fn` at a
declaration. Everywhere else `pure` stays an ordinary identifier.

A callable type, a protocol method, or a lambda states purity with an empty
effect clause:

```sigil
fn apply_all(values: list[int64], f: Callable[int64, int64] & {}) -> list[int64]:
    ...

let double = lambda x: int64 -> int64 & {} => x * 2
```

`pure fn f(...) -> T` and `fn f(...) -> T & {}` mean the same thing. The
grammar change is one line in `src/parser/sigil.ebnf`: `effect_clause`
accepts an empty set.

```ebnf
effect_clause = ampersand, lbrace, [ effect_type, { comma, effect_type } ], rbrace;
function_declaration = [ "pure" ], [ "async" ], [ reloadable ], function_keyword, ...
```

## Semantics

### Two new compiler-owned effects

The design reuses the machinery that already infers `Blocking` (SEP-022).
Two more compiler-owned effect names join the effect namespace:

| Effect | Inferred from |
|---|---|
| `Console` | `print()`, and string interpolation that calls an effectful `to_string()` which prints |
| `GlobalWrite` | assignment to a module-level binding; a mutating method call (`append`, `set`, `insert`, ...) or field write on a value read from a module-level binding |

Like `Blocking`, neither can be declared with `effect`, performed, or
discharged by `handle`. Both are inferred and propagated through direct
calls, imported functions, recursion, generic specializations, local
functions, lambdas, decorators, defaults, field initializers, and callable
values, exactly where SEP-022 propagates `Blocking`. A function's effective
effect set is then:

```text
declared user effects + inferred Blocking + inferred Console + inferred GlobalWrite
```

**A function is pure when its effective effect set is empty.** `pure` and
`& {}` assert this, and the analyzer rejects the declaration otherwise, with
the call or statement that introduced the effect:

```text
error: 'log_square' is declared pure but prints
  --> math.sl:3:5
help: the effect comes from print() here; remove it or drop 'pure'
```

Because purity is "empty effect set", everything SEP-022 already does for
effects applies with no new rules: a pure function may call another function
only when that function's effective set is empty; a pure protocol method
cannot dispatch to an impure witness; an override of a pure method must be
pure; a `handle` that discharges every user effect inside a pure function
keeps it pure.

### Compatibility: weak effects

Making `print` an effect everywhere would break programs. Today a function
that prints can be assigned to a bare `Callable[P, R]`, can be a `transform`
callback, and can run in `finally`. To keep every existing program valid,
`Console` and `GlobalWrite` are **weak** effects:

- Every existing check that compares effect sets (callable assignment,
  `transform` and `filter` callbacks, `finally`, override and witness subset
  rules, async entry points) ignores weak effects. Those checks keep their
  current meaning.
- A bare `Callable[P, R]`, a protocol method without an effect clause, and a
  function without an effect clause admit the weak effects implicitly. They
  still exclude user effects and `Blocking`, as today.
- Only an explicit empty set, written `pure` or `& {}`, excludes the weak
  effects.

So a pure function cannot call a parameter typed `Callable[int64, int64]`:
that type may print. It must ask for `Callable[int64, int64] & {}`. A
function value whose inferred set is empty converts to either type.

`Blocking` keeps its current, strong behavior.

### Parameters are read-only

Mutation of caller-visible values is not an effect in the effect set, because
it depends on which values a function received, not on what it calls. Inside
a `pure` function, v1 applies a body rule instead:

- A parameter of a mutable type (`list`, `set`, `map`, `array`, a class, or a
  protocol value holding a class) is read-only. Mutating methods and field
  writes on it are rejected, as they are today on a `const` binding
  ([SEP-002](002-variables.md)).
- The rule follows values derived from a parameter: an element, a field, or a
  local alias of a read-only value is read-only too, including when it is
  read back out of a local container.
- A method call on a read-only class value is allowed only when the method
  does not write to `self` or to anything reachable from it. The analyzer
  infers this per method, alongside effects.
- Reassigning the parameter name itself is allowed; it changes only the
  local binding.

Locals created inside the function are freely mutable: lists can grow, class
objects built in the body can be updated, loops can accumulate. Records are
already immutable ([SEP-016](016-records.md)), so record parameters need no
extra rule.

### What purity does not promise

- **Termination.** A pure function may loop forever or recurse without
  bound. Purity alone is therefore not enough for a function used inside a
  specification that a solver reasons about: a non-terminating pure function
  can make a false statement look provable. SEP-055 adds `decreases`
  measures and accepts only functions proven total in verified
  specifications. Runtime-checked contracts and refinements need only
  purity.
- **Absence of traps.** Integer overflow, division by zero, an invalid index,
  a failed `assert`, and allocation failure still trap.
- **Identity.** A pure function may allocate, and two calls may return
  different objects that compare equal.

Purity does promise that, for the same arguments, a call that returns
returns an equal value, and that skipping a call whose result is unused has
no observable effect other than a possible trap or non-termination.

### Reads of module bindings

A pure function may read module `const` bindings and module `let` bindings
that no code ever writes after initialization. Reading a binding that some
function writes is rejected in a pure function: its value depends on when the
call runs. This is checked with the same "known value" analysis that array
lengths already use ([SEP-009](009-collections.md)).

### Effects on other features

- **Lambdas and local functions** inferred with an empty set convert to
  `Callable[...] & {}`. A lambda that mutates a captured local of an
  enclosing pure function is allowed: that local belongs to the call.
- **Generics.** Purity is checked on the generic body, then confirmed per
  specialization, because a type argument may pick a method whose effects
  differ. A specialization that becomes impure is an error at the
  instantiation, the same way `Blocking` is reported today.
- **Async.** `pure async fn` is allowed: the body has no effects, and the
  Task carries none (SEP-023 already forbids user effects on Tasks).
- **Generators.** A `pure` generator ([SEP-041](041-generators-and-yield.md))
  yields values without side effects; `yield` itself is not an effect.
- **Tests.** `assert`, `assert_eq`, `assert_ne`, and `assert_matches` are
  not effects. They may appear in pure functions.

## Dependencies

- [SEP-022](022-effects.md): inference and propagation of compiler-owned
  effects. This SEP adds two names and the weak-effect rule.
- [SEP-002](002-variables.md): the existing check that rejects mutating
  methods on `const` bindings, reused for read-only parameters.
- [SEP-017](017-protocols.md) and [SEP-021](021-generics.md): witness and
  specialization checks that carry the new effects.

Optional: [SEP-055](055-static-verification.md). Without it, `pure` is a
complete, analyzer-checked property. With it, pure functions that are also
proven total become the vocabulary of contracts and refinements that the
solver reasons about. Termination checking is not a prerequisite of this
SEP.

Depended on by SEP-047, SEP-048, SEP-051, and SEP-055.

## Phasing

1. **MVP:** infer `Console` and `GlobalWrite`; parse `pure` and `& {}`;
   reject impure bodies of pure functions; read-only parameters with the
   conservative derived-value rule; diagnostics with the offending call.
2. Read-only inference for methods (`self` not written), so pure code can
   call query methods on class parameters.
3. Optional lint ([SEP-036](036-linter.md)): suggest `pure` on functions whose
   inferred set is already empty.

## Alternatives considered

- **`pure` as a standalone modifier with its own checker.** A separate
  pass walks bodies and rejects `print`, global writes, and impure calls.
  Rejected: it duplicates the effect inference that already follows calls
  through `Callable` values, protocol witnesses, generics, decorators, and
  defaults. Two analyses would drift; the effect form gets all of it for
  free.
- **Make `print` a strong effect.** Rejected: it breaks every program that
  passes a printing function as a bare `Callable` or prints in a `transform`
  callback.
- **Model parameter mutation as an effect (`Mutate`).** Rejected for v1:
  local mutation of fresh objects would carry the same effect unless the
  analyzer separated fresh from received objects, which is ownership
  analysis. Linear and affine values ([SEP-025](025-linear-types.md)) are
  the better long-term base for that.
- **Copy mutable arguments on entry to a pure function.** Rejected: hidden
  O(n) cost on every call.
- **Only `& {}`, no `pure` keyword.** Possible, and the semantics are
  identical. `pure` reads better on declarations; see open questions.

## Open questions

- Keep both spellings, or only `pure` on declarations and `& {}` on types?
- Should reading a module binding that is written elsewhere be a third weak
  effect (`GlobalRead`) instead of an error, so impure-but-read-only code can
  still be called from contracts?
- Does `Console` also cover stderr writes from future `std.io` functions
  (SEP-040), or do those get their own name?
- Is the derived-value rule for read-only parameters precise enough in
  practice, or does it reject too much code that reads nested collections?
- Should `--optimize` use purity, for example to mark pure functions
  `readonly` in LLVM? Purity does not exclude traps, so only attributes that
  tolerate traps are safe.

## Status

Proposed. No compiler stage implements `pure`, `& {}`, `Console`, or
`GlobalWrite`.

## See also

- [Algebraic Effects](022-effects.md)
- [Design by Contract](047-design-by-contract.md)
- [Static Verification](055-static-verification.md)
- [Compile-Time Execution](051-compile-time-execution.md)
- [Effects guide](../lang/04-expert/01-effects.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
