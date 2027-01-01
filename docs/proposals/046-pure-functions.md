---
sep: 046
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-23
superseded-by:
categories: [verification, type-system]
depends-on: [022]
related: [047, 051, 055]
---

# Pure Functions

> **Status:** implemented. Extends the effect system of [SEP-022](022-effects.md).

**Guide:** [Pure Functions](../lang/04-expert/12-pure-functions.md). **Example:** [`29-pure-functions.sl`](../examples/04-expert/29-pure-functions.sl).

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
lambdas. What the effect set does not track:

1. `print()`. SEP-022 and SEP-029 name it as the documented exception: it may
   run in a lazy `transform` callback, in `finally`, and in any function
   without an effect clause.
2. Writes to module-level bindings. A function can reassign a module `let`
   or mutate a module-level list, and still has an empty effect set.
3. Mutation of values the caller can see. A function that receives a
   `list[int32]` can `append` to it, and the caller observes the change.

A function that does all three has no effect clause and passes `--check`.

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
declaration. Class and protocol methods take it too, after their other
modifiers: `pub static pure fn`. Everywhere else `pure` stays an ordinary
identifier.

A callable type, a protocol method, or a lambda states purity with an empty
effect clause:

```sigil
fn apply_all(values: list[int64], f: Callable[int64, int64] & {}) -> list[int64]:
    ...

let double = lambda x: int64 -> int64 & {} => x * 2
```

`pure fn f(...) -> T` and `fn f(...) -> T & {}` mean the same thing, and
both are kept: `pure` reads better on a declaration, and only `& {}` can be
written in a type. As with any effect clause, `fn f() -> Callable[P, R] & {}`
declares `f` pure; a function that returns a pure function is
`fn f() -> (Callable[P, R] & {})`.

```ebnf
effect_clause = ampersand, lbrace, [ effect_type, { comma, effect_type } ], rbrace;
function_declaration = [ "pure" ], [ "async" ], [ reloadable ], function_keyword, ...
```

## Semantics

### New compiler-owned effects

Three more effects join `Blocking` (SEP-022) as effects that only the compiler
infers:

| Effect | Inferred from |
|---|---|
| `Console` | `print()`, and string interpolation that calls an effectful `to_string()` which prints |
| `GlobalWrite` | assignment to a module-level binding; a mutating method call (`append`, `set`, `insert`, ...) or field write on a value read from a module-level binding, including the static fields of a class |
| `External` | a native function of `std` that works outside of the program without blocking (timers, asynchronous files and sockets, the environment, child processes); a C function whose import does not end with `& {}`; reading or writing through a C pointer |

The names are only words for this document and for messages. No program can
write them: they are not reserved, so a program may declare its own
`effect Console`, and they cannot be performed or discharged by `handle`. All
are inferred and propagated through direct
calls, imported functions, recursion, generic specializations, local
functions, lambdas, decorators, defaults, field initializers, and callable
values, exactly where SEP-022 propagates `Blocking`. A function's effective
effect set is then:

```text
declared user effects + inferred Blocking + Console + GlobalWrite + External
```

**A function is pure when its effective effect set is empty.** `pure` and
`& {}` assert this, and the analyzer rejects the declaration otherwise, with
the call or statement that introduced the effect:

```text
error[E0390]: 'area' is declared pure but calls 'square', which prints
  --> shapes.sl:9:12
  |
9 |     return square(side)
  |            ^^^^^^
  = note: 'square' calls 'log' at line 6; 'log' prints at line 2
  = help: Remove the statement, or drop `pure`
```

The position is the statement of the pure function. When the effect is further
away, the note follows it from call to call.

| Code | Meaning |
|---|---|
| `E0390` | a pure function has an effect |
| `E0391` | a pure function changes a value that its caller can see |
| `E0392` | a pure function reads a module variable that can change |
| `E0393` | a function value, an override, a method of a protocol, or a type argument is not pure where a pure one is required |

The standard output and error files of `std.files.io` need no rule of their own:
their methods carry `Blocking`. An in-memory `io.buffer()` is a value like a
list, so a pure function can fill one that it created. A pure function can
import C functions that are declared pure, such as
`extern 'C' fn abs(x: int32) -> int32 & {}`; the compiler trusts that clause.
The call still needs [`unsafe:`](038-ffi.md#calls-of-c-functions): pure does not mean safe.

Because purity is "empty effect set", everything SEP-022 already does for
effects applies with no new rules: a pure function may call another function
only when that function's effective set is empty; a pure protocol method
cannot dispatch to an impure witness; an override of a pure method must be
pure; a `handle` that discharges every user effect inside a pure function
keeps it pure. A call through a class can run the override of any subclass, so
every override in the program counts, unless the called method is itself
declared pure. With more than one base class, the method that runs is the first in
the order of the class of the object, so `class C(M, A)` can bring a method of `M`
to a call through `A`. The same order decides what `super` calls, and whether `C`
keeps a promise of `A` (`E0393` when it does not).

An override of a pure generic method that shows its argument, or calls a method of
it, depends on the type that the call gives. It must say `pure` itself; each call
then checks that type. The parameters of both match by position, so the override can
give them other names.

A default is part of the call that omits the argument. So the default that a protocol
gives to a parameter counts for the code that calls the requirement, and not for the
class that has the method. A base constructor that runs without `super(...)` runs with
its defaults, and they count for the code that creates the object.

### Compatibility: weak effects

Making `print` an effect everywhere would break programs. Today a function
that prints can be assigned to a bare `Callable[P, R]`, can be a `transform`
callback, and can run in `finally`. To keep every existing program valid,
`Console`, `GlobalWrite` and `External` are **weak** effects:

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
function value whose inferred set is empty converts to either type: the
function does not have to say `pure`. This works for the name of a function, a
lambda, and a local variable that only ever holds such functions. A parameter,
a field, or the result of a call is known by its type alone. A pure function
type converts to the bare one, but `list[Callable[P, R] & {}]` does not convert
to `list[Callable[P, R]]`: through the second name, a function that prints
could be added.

The type of a member is the same type only with the same `& {}`. A class whose
field is a `Callable[P, R]` does not satisfy a protocol that asks for a
`Callable[P, R] & {}` there, and the reverse, since the protocol could store
another function in it. The same holds for the parameters and the result of a
method, the type arguments, two parents with the same field, and the types that
a decorator takes and returns.

`Blocking` keeps its current, strong behavior.

### What the analysis does not follow counts as an effect

The analyzer reads the body of every function that a pure function reaches. Where
it cannot read further, it assumes the worst, and then makes exceptions for the
cases that it can prove:

- A call whose function is not known, such as a parameter or a field typed
  `Callable[P, R]`, is an effect (`E0390`).
- A list or an object that reaches such a call can be changed by it. When it
  comes from a parameter, the pure function changes that parameter (`E0391`);
  when it comes from a module variable, that variable is one that changes
  (`E0392`).
- A function value that is stored in a list or a field, also by another
  function, can be the one that a later call through that list or field runs.
- A kind of expression or statement without a rule of its own is an effect.

The exceptions are what keeps ordinary code valid. A string, a number, a tuple of
them and any other value that nothing can change is safe to give to any code, and
the result of `s.split(',')` is a new list. A type with `& {}` or a protocol method
that is declared pure promises that the call changes nothing.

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
  read back out of a local container, or returned by another function.
- The rule follows calls. For each function and method, the analyzer infers
  which parameters it changes, `self` included. A pure function can pass its
  own list to a function that fills it, and cannot pass a parameter there. In
  the same way, it can call a query method of a class parameter and not one
  that writes a field.
- An `Iterator` parameter is read-only too, so it cannot be consumed: the
  caller would see it move.
- A function value holds what it captured. When `f` captured a list, a result of
  `f` can be that list, so it is as read-only as `f` itself.
- A value that crosses between a computation and its handler, through
  `perform` or `resume`, is read-only on both sides.
- The rule is conservative. A local variable that holds a parameter in one
  branch and a new object in the other counts as the parameter. Assigning a
  new value to the name, as in `values := [...values]`, ends the restriction
  when it is a statement of the block that declares the name; for a parameter,
  that is the body of the function. In an inner block, such as an `if` or a
  loop, or inside an expression, such as `ready and (values := []).len() == 0`,
  it may not run. The name then still means the parameter, in that block too. A
  copy with a name of its own works everywhere: `let copy = [...values]`.
- The same object can be found in more than one place: two fields of a result, a
  captured value and an argument. Changing it through one of them changes it for
  all.
- Two values that a function can return are apart. After `if ready: return values`
  the function can fill a new list and return that one.
- What a function does after it returned counts too. See
  [Parts and later changes](#parts-and-later-changes).
- A constructor can be pure: it writes the fields of an object that no one
  else has yet. It cannot change what a field holds by default when that is a
  value of the module: with `pub log: list[int32] = SHARED`, `self.log.append(1)`
  changes `SHARED`.
- Reassigning the parameter name itself is allowed; it changes only the
  local binding.

Locals created inside the function are freely mutable: lists can grow, class
objects built in the body can be updated, loops can accumulate. Records are
already immutable ([SEP-016](016-records.md)), so record parameters need no
extra rule.

### Parts and later changes

The analysis follows which values can be the same object, and it does not run the
code. So there is always a point where it cannot tell two parts of a value apart.
One rule covers all of those points: **parts that are not told apart are one part**.
A change of any of them changes all of them, and a value that is stored in one can be
found in each. Nothing is forgotten, so the result can be a wrong error, and never a
wrong promise. The parts that become one are:

- the elements of a list, a set, a map or an array;
- everything that is more than six fields or elements below a parameter, or below a
  field with the same name, as in `node.left.left`;
- everything below a value that can be more than twelve different parts of the
  parameters;
- every part of a value that only a type describes, such as the result of a
  `Callable[...] & {}`.

A function that only reads keeps this to itself. A function that stores something in
such a part tells its callers that the parts are one.

Some code runs after its caller has the result: the rest of a generator after a
`yield`, a `transform` or `filter` stage, and a `Task`. The analysis has no order for
that code, so a change that can happen later happens at every point. What such code
changes in its own object is a fact of the result:

```sigil
fn boxes() -> Iterator[Box]:
    let box = Box()
    yield box
    box.values.append(1)
    yield box

pure fn fill(values: list[int32]) -> Result[None, PipelineError]:
    for box in boxes():
        box.values := values    # E0391: `boxes` appends to it later
    return Ok(None)
```

`fill` may read each `box`, keep it, or give it a copy with `[...values]`.

A change of an object that the function just made is the one place where the order of
the statements counts. A function can fill a new object and then store it next to a
parameter:

```sigil
pure fn with_total(rows: list[Row]) -> list[Row]:
    let out = [...rows]
    let total = Row()
    total.cells.append('total')    # no one else has `total` yet
    out.append(total)
    return out
```

This holds only while nothing can run the statement again or later. In a loop the
object must come from the same round, and a closure, a generator, a task or a lazy
stage gets no such exception.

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
no observable effect other than a possible trap or non-termination. What a
function value captured counts as one of its arguments: a `Callable[...] & {}`
that reads a captured list gives another result after that list changes.

### Reads of module bindings

A pure function may read module `const` bindings and module `let` bindings
that no code ever changes after its declaration. Reading a binding that
something changes is an error (`E0392`): its value depends on when the call
runs. The rule follows calls like an effect does, and it looks at the whole
program: a list that another module appends to is a changed binding, also when
that module gets the list from a function, holds it under another name or in a
field, or gives it to code that the analysis does not follow. The same holds for a `const` that
holds a mutable collection or object, and for static fields.

### Effects on other features

- **Lambdas and local functions** inferred with an empty set convert to
  `Callable[...] & {}`. A lambda or local function that changes a captured
  local of an enclosing pure function is allowed, because that local belongs to
  the call. It is not pure itself, so it cannot be passed as `& {}`.
- **Generics.** Purity is checked on the generic body, then confirmed per
  specialization, because a type argument may pick a method whose effects
  differ. A type argument whose method has an effect is an error (`E0393`) at
  the call that gives it, also when that call reaches the pure function through
  other generic functions, when an object of a generic class converts to its base
  or to a protocol, and when the generic function is used as a value. A bound whose protocol declares the method pure
  settles the question in the bound. The check of a function value inside a
  generic body needs such a bound.
- **Protocols.** A protocol method can be `pure`. Every class that converts to
  that protocol must have a method without effects; it does not have to say
  `pure`. A pure function cannot call a method through a protocol that does not
  declare it pure, except `to_string`, `equals` and `hash` (see the next points). A
  requirement can come from several places ([SEP-058](058-core-protocols.md)): a parent protocol, the
  protocol itself, or the parts of a bound `A & B`. One `pure` among them is
  enough, since a type that fits all of them has a pure method. A child can
  add `pure` to what it inherits, and cannot remove it. A static requirement and a
  static method of a class take `pure` as well: `static pure fn make() -> Self`.
- **Text of a value.** `string(x)`, a template, `x.to_string()` and the report of a
  failed `assert` run the `to_string` of the real
  class of each object in the value, also of an object in a collection, an
  `Option`, a `Result` or a union. Every class that such an object can have needs
  a `to_string` without effects: the class and its subclasses for a class
  type, and the classes of the program that have the methods of the protocol for a
  protocol type. A protocol that declares `pure fn to_string` settles it, and a
  type parameter is decided by the call that gives the type. A class without
  `to_string` shows its name, which is pure. A record cannot hold an object, so its
  text is pure.
- **Comparing and hashing.** `==`, `!=`, `in`, `contains`, `hash(x)`, an
  asserted comparison and the keys of a set or a map run the `equals` and `hash` of the objects in the
  values ([SEP-058](058-core-protocols.md#rules-for-a-class)). The rule is the one of
  a text: each class that an object can have needs methods without effects, and a
  class without them compares identity, which is pure. A tuple keeps a copy of a set
  or a map in it, and the copy hashes the keys again.
- **`@finishes`.** To finish a value ([SEP-025](025-linear-types.md)) is to change
  it, so a pure function can finish a value that it created, and cannot finish one
  that it received; a function with `@finishes` is never pure itself.
- **Decorators.** The name of a decorated function means what the decorator
  returns. A decorated `pure fn` needs a decorator whose result is
  `(Callable[...] & {})`, and a decorator parameter of that type accepts only
  pure functions.
- **Async.** `pure async fn` is allowed: the body has no effects, and the
  Task carries none (SEP-023 already forbids user effects on Tasks).
- **Generators.** A `pure` generator ([SEP-041](041-generators-and-yield.md))
  yields values without side effects; `yield` itself is not an effect.
- **Tests.** `assert`, with or without `matches`, is
  not an effect. They may appear in pure functions.

## Implementation

`src/analyzer/purity/` computes the effects of a function from the analyzed
program: names, calls and types are already resolved, so the compiler resolves
each call once. It reads only the functions that a
question reaches, and follows them to a fixed point. A program that never says
`pure` or `& {}` is not read at all, so its `--check` costs the same as before.

`& {}` is part of a function type. The weak effects are not: they never decide
whether two types are equal, which keeps every existing program valid.

Other parts of the compiler ask the same analysis. After analysis,
`analysis["purity"].call_impurity(call)` returns None for a call with no effect
of any kind, declared pure or not, and otherwise the chain of statements that
leads to the effect. A call of a local function or lambda is answered like any other,
from the function around it. The effects of its arguments and of its receiver count too, and
the answer does not depend on earlier questions. Code that runs earlier, inside the analyzer, records a
promise in `src/analyzer/purity/requests.py` and the check verifies it.

`--optimize` does not use purity yet.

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

All three phases are implemented.

1. **MVP:** infer `Console` and `GlobalWrite`; parse `pure` and `& {}`;
   reject impure bodies of pure functions; read-only parameters with the
   conservative derived-value rule; diagnostics with the offending call.
2. Read-only inference for methods (`self` not written), so pure code can
   call query methods on class parameters.
3. The lint rule `pure-candidate` ([SEP-036](036-linter.md)) suggests `pure` on
   functions whose inferred set is already empty. It is off unless a project
   turns it on.

## Alternatives considered

- **`pure` as a standalone modifier with its own rules.** Rejected: purity is
  the empty effect set, so handlers, protocols, overrides and generics follow
  the rules that effects already have.
- **Store the weak effects in the inferred sets of every signature.** Rejected:
  every check that compares effect sets would have to ignore them, and the
  module would be analyzed again whenever a body has more of them than its
  signature. Computing them on demand gives the same answers and costs nothing
  to the programs that do not ask.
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
  identical. `pure` reads better on declarations.

## Resolved questions

- **Both spellings stay:** `pure` on declarations and `& {}` on types.
- **Reading a binding that is written elsewhere is an error**, not a third
  effect. A later SEP can relax it without breaking programs.
- **Console output of `std.files.io`** is already `Blocking`, so it needs no name. Other
  natives that work outside of the program are `External`.
- **The derived-value rule** also reads calls, so code with nested collections
  and helper functions passes. What stays rejected is listed under
  [Parameters are read-only](#parameters-are-read-only).
- **`--optimize` does not use purity.** Only attributes that tolerate traps would
  be safe.

## Status

Implemented: parser, analyzer, formatter, and the lint rule. Purity does not
change generated code.

## See also

- [Algebraic Effects](022-effects.md)
- [Design by Contract](047-design-by-contract.md)
- [Static Verification](055-static-verification.md)
- [Compile-Time Execution](051-compile-time-execution.md)
- [Pure functions guide](../lang/04-expert/12-pure-functions.md)
- [Effects guide](../lang/04-expert/01-effects.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded effect checking as the basis for purity and linked contracts, compile-time
  execution and verification.

### Update — 2027-01-01

- [SEP-122](122-unified-test-api.md) replaced the assertion builtins with forms
  of `assert`. The report of a failed comparison formats both operands, so a
  plain `assert a == b` of objects now counts their `to_string`. Compatibility: a call of `assert_eq`, `assert_ne` or `assert_matches` no longer compiles.
