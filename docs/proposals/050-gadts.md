---
sep: 050
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [type-system]
depends-on: [021, 049]
related: [043, 048]
---

# GADTs

> **Status:** implemented: see [Phasing](#phasing).
> Extends [SEP-049](049-sum-types.md).

**Guide:** [Enums](../lang/03-advanced/08-enums.md#variants-that-fix-the-type). **Example:** [`15h-gadts.sl`](../examples/03-advanced/15h-gadts.sl).

## Motivation

A generic sum type ([SEP-049](049-sum-types.md)) gives every variant the same
result type: each variant of `Tree[T]` is a `Tree[T]`. Some data needs each
variant to fix the type argument differently. The classic case is a typed
expression tree:

```sigil
enum Expr[T]:
    IntLit { value: int64 } -> Expr[int64]
    BoolLit { value: bool } -> Expr[bool]
    Add { left: Expr[int64], right: Expr[int64] } -> Expr[int64]
    Cond { cond: Expr[bool], then: Expr[T], other: Expr[T] } -> Expr[T]
    Equal { left: Expr[int64], right: Expr[int64] } -> Expr[bool]
```

With these declarations `Expr.Add { left: Expr.IntLit { value: 1 }, right:
Expr.BoolLit { value: true } }` is a compile error, and an evaluator needs no
runtime type tags or casts. (`If` cannot name a variant: it differs from the reserved
word `if` only by its case.)

```sigil
pure fn eval[T](expr: Expr[T]) -> T:
    return match expr:
        IntLit { value } => value                  # T is int64 here
        BoolLit { value } => value                 # T is bool here
        Add { left, right } => eval(left) + eval(right)
        Cond { cond, then, other } => eval(cond) ? eval(then) : eval(other)
        Equal { left, right } => eval(left) == eval(right)
```

Generalized algebraic data types (GADTs, from GHC Haskell) let invalid
states fail to type-check. That is a static guarantee of the kind the
SEP-046 to SEP-055 series aims for: the type of a value carries a proven
fact about its shape.

## Syntax

A variant of a generic enum may end with `-> Name[Args]`, where `Name` is
the declaring enum. This is its result type:

```ebnf
enum_variant = identifier, [ lbrace, ... , rbrace ], [ arrow, type ], newline;
```

Rules:

- The result type must be the declaring enum applied to arguments:
  `-> Expr[int64]`, `-> Expr[T]`, `-> Pair[A, B]`.
- A variant without `->` has the default result type, the enum applied to
  its own parameters (`Expr[T]`), so SEP-049 enums are unchanged.
- Every type variable used in a variant's fields must appear in its result
  type. A variable that appears only in fields would be existential; that is
  rejected in v1 (`E0435`).
- An argument can be a concrete type, a parameter of the enum at any place, or
  a type that holds parameters: `-> Pair[int64, B]`, `-> Pair[B, A]`,
  `-> Same[A, A]`, `-> Expr[list[T]]`.
- A parameter inside a `Union`, a junction, or a function type of a result type
  is `E0435`. `Union[T, bool]` is `Union[int64, bool]` for two different `T`, so
  such a type does not say what `T` is.

No other syntax changes. Construction and patterns are those of SEP-049.

## Semantics

### Construction

A constructor's type is its result type with its variables solved from the
fields. `Expr.IntLit { value: 1 }` has type `Expr[int64]`. An expected type
that conflicts with the result type is an error:

```text
error[E0300]: Expr.IntLit builds Expr[int64], expected Expr[bool]
```

### Matching and local type equalities

When the subject has type `U[S]` and an arm matches variant `V` with result
type `U[R]`, the arm is checked under the equality `S = R`:

- If `S` is a type parameter of the enclosing function (`T` in `eval`), the
  arm is checked with `T` replaced by `R`. In the `IntLit` arm, `value:
  int64` is a valid `T` result because `T = int64` there.
- If `S` is concrete and cannot unify with `R`, the variant is impossible for
  this subject. An arm for it is error `E0321` (cannot match), and
  exhaustiveness does not require it. A `match` on an `Expr[bool]` needs no
  `IntLit` arm.
- Equalities hold only inside the arm, including its guard and bindings. They
  do not leak to code after the `match`.
- Inside the arm, the equality replaces `T` everywhere that the arm can see: in
  the types of its bindings, of the variables around the `match`, of the
  expected result, and in a written `T`. With `T = int64`, an outer
  `items: list[T]` is a `list[int64]` there.
- A `T` written in the pattern is replaced too, wherever in the pattern the variant
  is: `(IntLit, other: Expr[T])` binds an `Expr[int64]`.
- Equalities compose. A `match` inside the arm sees the types with the outer
  equality applied, so a variant that contradicts it is impossible there.
- An equality holds in the whole pattern of its arm, also to the left of the
  variant that gives it: `(5, IntLit)` matches a `tuple[T, Expr[T]]`. This is
  sound because the order of the tests at run time does not matter. The pattern
  exists only in the specializations where all of its equalities are true. Two
  variants that contradict each other make the second one impossible.
- An arm with alternatives, `IntLit or Add`, has the equalities that all of its
  alternatives give.
- Only the arm of a `match` can have equalities. In a `catch`, a variant that needs one is
  `E0435`; bind the whole error there, and match on it.
- Two types are equal only when they are the same type. A refinement type is not
  its base: with `type Age = int32 where ...`, a variant `-> Expr[Age]` is
  impossible for an `Expr[int32]`, and an `Expr[Age]` does not convert to an
  `Expr[int32]` ([SEP-048](048-refinement-types.md)).
- Only the type parameters of a function get equalities. In a method of a
  generic class, the parameters of the class stay unknown types in every arm. An
  arm that needs the equality is a type error there; write a function that the
  method calls.

The analyzer solves these equalities with first-order unification, described
next. No constraint solver and no type-level computation are involved.

### Unification

A pattern for variant `V` on a subject `U[S1, ..., Sn]` compares each `Si` with the
argument `Ri` of the result type of `V`. The parameters of the variant are fresh names
that only this pattern has. The rules, tried in this order for each pair:

1. **Same type.** Nothing to learn.
2. **A parameter of the variant** gets the type at the other side.
3. **A type parameter of the function** gets the type at the other side. Of two such
   parameters, the later one becomes the earlier one: a `Same[A, A]` matched on a
   `Same[T, U]` makes `U` be `T` in the arm.
4. **Occurs check.** A parameter is never a type that holds it. `T = list[T]` has no
   solution, so the variant is impossible (`E0321`).
5. **Undecided.** An associated type, or a `Union`, a junction or a function type that
   holds a parameter, teaches nothing, and the variant stays possible.
6. **Structure.** Two types with the same constructor compare part by part: `list[A]`
   with `list[int64]` gives `A = int64`.
7. Any other pair is a contradiction, and the variant is impossible.

A new fact replaces its parameter in all pairs that are left and in all facts found
before, so the order of the arguments does not matter.

In rule 3 the other side can hold a parameter of the variant that nothing gives a type:
for `Many { items: list[T] } -> Expr[list[T]]` on an `Expr[U]`, `U` is a list of
something. That something is a part of `U`, and the arm calls it `U.element`:

- `U` is `list[U.element]` in the arm, and `items` is a `list[U.element]`.
- A part is a type parameter for the rest of the arm. It has the bound of the parameter
  that it stands for, and a nested pattern can give it a type.
- No source can write it. Its specialization is the part of the type argument at that
  place, so it needs no value at run time, and no existential type exists.
- It has a meaning only in the arm. A `match` or a variable around the `match` that would
  get such a type is error `E0373`.

In a specialization, an arm is dead when an argument of its subject and the argument of
the result type, both with the type arguments in place, are different types. A
refinement counts as its base there, since both share the compiled code.

### The type of the match

Two arms can have different types that are both `T`: `int64` in one, `bool` in the
other. Their common type says nothing, so a `match` with an equality in an arm does not
join its arms. Each arm is checked against the expected type of the `match`, under its
own equality. Without an expected type the arms must have a common type; otherwise it is
error `E0373`, which asks for one, as in `let value: T = match expr:`.

The expected type reaches a `match` in any place that has a type: a `return`, a
declaration, an assignment, a field, a branch of `?:`, an element of a literal, an
argument, and the arm of another `match`. For a parameter of a generic function, that type
comes from the arguments before the `match` and from the expected result of the call. When
neither tells it, write the type argument: `same[T](match expr: ...)`.

Only a `match` that is itself the value of the place takes this type. As an operand, as in
`2 + (match expr: ...)`, or in a cast, its arms must have the same type. Under `try` at a
place of type `T`, each arm is a `Result[T, E]`. When the type of the place names no type
parameter, no arm can say more about it, and the arms are joined as in any other `match`.

A type error in an arm names the equalities of the types in its message:

```text
error[E0300]: This arm gives bool, and the match has the type int64 here
   = note: In this arm T is int64
```

### Impossible variants

`E0320` does not list a variant that the subject cannot hold: it is not missing. An arm
for it is `E0321`, as for a `_` that nothing can reach, and the message says which type
the variant builds and which type the subject has:

```text
error[E0321]: BoolLit builds Expr[bool], so it never matches a value of Expr[int64]
```

Both rules also hold for an `Expr` inside a `Result`, an `Option`, a tuple, a record, or
another variant: see [Coverage of parts](043-union-type-patterns.md#coverage-of-parts).

### Monomorphization

Generics are specialized at compile time ([SEP-021](021-generics.md)). For
GADTs this means:

- The generic body is checked under the local equalities above, once. Some
  questions wait for the type arguments of each specialization, as in every
  generic function: whether a type can be a set element, a map key, or a matrix
  element, whether it has a text for `print`, and the bounds of nested calls.
  Those checks skip the arms that are dead in the specialization. So an arm adds
  no error to a specialization that never runs it.
- In the specialization `eval[int64]`, the `BoolLit` arm is dead: its
  equality `int64 = bool` is false. Codegen drops arms whose equality fails
  for the concrete arguments; the tag test for them is never emitted.
- Recursion at other type arguments (`eval(cond)` is `eval[bool]` inside
  `eval[T]`) creates further specializations. The set must be finite. A
  declaration whose recursion grows the type without bound (polymorphic
  recursion such as `Nest[T]` calling itself at `Nest[list[T]]`) is rejected
  with `E0379`, the rule that SEP-021 has for every generic: a type argument may
  be at most 32 types deep. The limit is on the type, so it is neither per
  declaration nor per program. A dead arm adds nothing to
  this growth.

### Layout

A GADT value has the layout of a SEP-049 enum specialized at its concrete
arguments. A variant impossible for those arguments still has a tag value,
but the specialization never stores it.

So only the variants that are possible for the type arguments decide whether an enum has a
text or a hash, or can cross to a worker. An `Expr[int64]` can be an element of a set even
when a variant that builds an `Expr[list[string]]` holds a list. For an unknown `T` every
variant counts.

### Static facts

The local equalities are type-level facts proven by the type checker. With
[SEP-055](055-static-verification.md) they also become solver assumptions on
the arm's path, together with the variant facts of SEP-049. A function such
as `eval` therefore needs no runtime checks for "wrong kind of node": that
class of bug is ruled out before verification starts.

## Dependencies

- [SEP-049](049-sum-types.md): enums, construction, patterns,
  exhaustiveness. Required.
- [SEP-021](021-generics.md): specialization, with its depth limit; this SEP
  adds dead-arm elimination.
- [SEP-043](043-union-type-patterns.md): coverage checker, extended with
  impossible variants.

Optional: [SEP-055](055-static-verification.md). GADTs are complete without
it.

## Cost

This is the most expensive analyzer work of the series. The analyzer must:

- carry per-arm type equalities through checking of the arm body;
- substitute them into expected types, bindings, and return checks;
- decide impossible variants during exhaustiveness;
- detect unbounded specialization.

Outside such an arm, a generic body is checked with opaque type parameters.

## Phasing

All phases are implemented.

1. Per-variant result types with concrete arguments (`-> Expr[int64]`), or the enum's own
   parameter unchanged, local equalities for function type parameters, impossible-variant
   coverage, dead-arm elimination.
2. Result types with other uses of variables (`-> Pair[B, A]`, `-> Expr[list[T]]`),
   by the rules of [Unification](#unification).
3. Diagnostics that show the equality in force in an arm.

Existential variants are out of scope; see open questions.

## Alternatives considered

- **Runtime tags and casts** (an untyped `Expr` with `as_int()` methods that
  trap). Works today with classes. Rejected as the target: the invalid tree
  type-checks and fails at run time.
- **One enum per result type** (`IntExpr`, `BoolExpr`). Works with SEP-049
  alone, but `Cond` needs a copy per type and `eval` splits into one function
  per type.
- **Full type-level computation** (type families, dependent types as in
  Lean). Rejected: far beyond what monomorphization and first-order
  unification support, and not needed for the motivating cases.
- **Existential variants in v1.** Rejected: an existential type has no single
  specialization, so it needs a boxed or dictionary-passing representation
  that Sigil's specializer does not have.

## Decisions

- A variant is named `Cond`, not `If`.
- The depth limit of specialization is the existing one (`E0379`).
- Equalities apply to the type parameters of functions only, not to those of a
  generic class.
- `E0320` leaves impossible variants out, and an arm for one is `E0321`.
- The arms are checked, not joined.
- Existential variants stay out.

## Deferred

- v1 has no existential variants. A later proposal can consider protocol values
  ([SEP-017](017-protocols.md)), which already erase a concrete type behind
  a witness.

## Status

Implemented in the parser, the formatter, the analyzer, and code generation;
[`15h-gadts.sl`](../examples/03-advanced/15h-gadts.sl) covers it.

## See also

- [Sum Types](049-sum-types.md)
- [Generics](021-generics.md)
- [Union Type Patterns](043-union-type-patterns.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Connected GADTs to generics and sum types and linked the related refinement rules.

### Update — 2026-12-30

- Recorded existential variants as deferred.
