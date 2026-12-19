---
sep: 049
status: proposed
proposed: 2026-12-19
approved:
implemented:
superseded-by:
---

# Sum Types

> **Status:** proposed. Design only; nothing is implemented. All syntax on
> this page is proposed. Prerequisite of [SEP-050](050-gadts.md).

## Motivation

Sigil can describe "all of these fields" with records
([SEP-016](016-records.md)) and classes ([SEP-012](012-classes.md)), but not
"exactly one of these cases" as a declared type. Today the options are:

- `Union[A, B]` ([SEP-043](043-union-type-patterns.md)), which is structural
  and selects by member *type*. Two cases that carry the same payload type,
  such as `Celsius(float64)` and `Fahrenheit(float64)`, cannot be told apart,
  and every case needs its own top-level record.
- The builtin `Option[T]` and `Result[T, E]`, which are fixed shapes.
- A class hierarchy, which has no exhaustiveness check and no downcast
  pattern (SEP-033, SEP-043).
- Protocols ([SEP-017](017-protocols.md)), which are open by design.

SEP-043 lists declared tagged unions as the natural next step, and the
grammar already reserves the shape: `union_declaration` in
`src/parser/sigil.ebnf` has variants with a tuple or inline record payload.
The parser rejects it today (`union` at the start of a line is a parse
error), so the form is free to define.

Sum types are also part of the static-guarantee story: exhaustiveness proves
at compile time that every case is handled, and pattern facts feed the
optional verifier ([SEP-055](055-static-verification.md)).

## Syntax

```sigil
union Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 }
    Empty

union Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }
```

A variant is a name, optionally followed by a brace block of typed fields.
Field rules follow records: types are required, defaults are allowed, and
names are unique within the variant.

Construction is qualified by the union name and uses record construction
syntax:

```sigil
let a: Shape = Shape.Circle { radius: 1.0 }
let b = Shape.Empty
let t: Tree[int32] = Tree.Node { left: Tree.Leaf, value: 1, right: Tree.Leaf }
```

Generic arguments are inferred from fields and from the expected type, as
for generic records ([SEP-021](021-generics.md)). `Tree.Leaf` alone needs an
expected type.

Patterns match variants by name, qualified or unqualified, using the record
pattern forms of [SEP-015](015-match.md) and SEP-033:

```sigil
pure fn area(shape: Shape) -> float64:
    return match shape:
        Circle { radius } => 3.14159 * radius * radius
        Rect { width, height } => width * height
        Empty => 0.0
```

A bare name that equals a variant of the subject's union is a variant
pattern, not a binding. Binding such a name in that `match` is therefore
impossible; use another name.

Grammar change in `src/parser/sigil.ebnf`, replacing the reserved shape:

```ebnf
union_declaration = "union", identifier, [ type_parameters ], colon, union_block;
union_block = indent, union_variant, { union_variant }, dedent;
union_variant = identifier, [ lbrace, [ record_field_inline,
                { comma, record_field_inline } ], rbrace ], newline;
record_field_inline = identifier, colon, type, [ equal, expression ];
```

The lexer maps both `union` and `Union` to one keyword token. The parser
tells them apart by position: a lowercase `union` at the start of a
declaration followed by a name is a declaration; `Union[` in a type is the
structural union. `Union Shape:` is rejected.

## Semantics

### Value model

A sum-type value is an immutable value, like a record. Fields are
deep-frozen on construction under the same storage rules as record fields
(SEP-016). Equality compares the variant, then the fields in declaration
order. A sum type is hashable when every field of every variant is hashable.
`print` shows `Circle { radius: 1.0 }`, the record form, with the variant
name.

### Variants are not types (v1)

`Shape.Circle` is a constructor and a pattern, not a type. A function cannot
take a `Shape.Circle` parameter, and a `match` arm does not narrow the
subject's type outside its bindings. Variant types are an open question.

### Exhaustiveness

Coverage is per variant and reuses the SEP-043 checker:

- An arm covers a variant when it has no guard and its field patterns are all
  names or `_`.
- A missing variant is error `E0320`, listing every missing variant.
- An arm that cannot match is error `E0321`.
- A final `_` covers the rest.

A union declared in another module is closed: adding a variant is a breaking
change for every exhaustive `match`, which is the point.

### Generics

`union Tree[T]` is specialized per type argument, like generic records and
classes. The SEP-043 rule holds: coverage checks run on the generic body
once; a specialization never adds coverage errors.

### Recursive variants

A field whose type contains the union itself, directly or through another
declared union, `Option`, a tuple, or a record, makes the union recursive.
Recursive fields are stored indirectly: the field holds a reference-counted
pointer to a heap cell with the field's value. The compiler chooses this
automatically; there is no `indirect` marker.

Because values are immutable, a recursive value cannot point back to itself,
so reference counting reclaims every cell and no cycle collector is needed.
Collections of the union (`list[Tree[T]]`) already store values out of line
and do not need the extra indirection.

Records still reject recursive layouts (SEP-016). A record that needs
recursion can wrap its recursive part in a sum type.

### Layout

A non-recursive sum type is stored as `{ i8 tag, payload }`, where the
payload has the size and alignment of the largest variant. This follows the
native union layout that SEP-043 uses (`{ i8 tag, i64 payload, inline
members... }`); whether sum types share that layout code or get their own is
an implementation choice. The tag is the variant's declaration index.
Variant order is not a stable ABI.

### Relation to `Union[A, B]`, `Option`, and `Result`

- A declared union is nominal and selects by variant name. `Union[A, B]` is
  structural and selects by member type. They coexist; a declared union can
  be a member of a `Union[...]` and of an `Option`.
- `Option` and `Result` stay builtin. They could be written as declared
  unions, but their runtime layouts, `try`, `??`, and `?.` are already
  specified; changing them is out of scope.

### Effects and contracts

Construction evaluates field defaults with their effects, as for records
(SEP-022). A union may declare an `invariant` per variant once
[SEP-047](047-design-by-contract.md) lands; the syntax is an open question.

### Static facts

Inside an arm, the analyzer knows which variant the subject holds and the
values of its fields. With SEP-055 these facts become solver assumptions on
that path: after `Circle { radius } =>`, the verifier knows the subject is a
`Circle` with that radius, and a contract that depends on the variant can be
proven per arm.

## Dependencies

- [SEP-016](016-records.md): field rules, immutability, storage.
- [SEP-015](015-match.md) and [SEP-043](043-union-type-patterns.md): pattern
  matching, exhaustiveness checker, and native union layout.
- [SEP-021](021-generics.md): specialization of generic unions.

Optional: [SEP-055](055-static-verification.md), which uses pattern facts as
assumptions. Sum types are complete without it.

Depended on by [SEP-050](050-gadts.md).

## Phasing

1. **MVP:** non-generic, non-recursive unions with unit and field variants,
   qualified construction, patterns, exhaustiveness, equality, hashing,
   `print`.
2. Generic unions.
3. Recursive variants with automatic indirection.
4. Effect operation arguments and results with sum-type payloads (clone-safe
   layout, SEP-022 follow-up).

## Alternatives considered

- **Positional variants** (`Circle(float64)`), reserved by the current EBNF
  sketch as `tuple_type`. Deferred: named fields match record construction
  and patterns, and positional payloads add a second construction form.
  They can be added later without breaking programs.
- **Parenthesized fields** (`Circle(radius: float64)`), as in the design
  note. Rejected: Sigil constructs records with braces, and a call-like form
  would suggest a function.
- **Unqualified constructors** (`Circle { radius: 1.0 }`). Rejected for
  expressions: they would collide with record names in scope. Patterns can be
  unqualified because the subject type resolves them.
- **Explicit `indirect` on recursive variants** (Swift). Rejected: the
  compiler can find recursion itself, and the marker adds nothing for users.
- **`enum` for this feature.** `enum` is reserved separately by the grammar
  for name-only enumerations. A sum type with only unit variants covers that
  case; whether `enum` becomes sugar for it is an open question.

## Open questions

- Should variants become types (`Shape.Circle` as a parameter type), with
  narrowing after a type test?
- Positional variants: add in v1 or later?
- Should `enum Color: Red, Green` become sugar for a unit-only `union`, or
  stay reserved?
- Syntax for per-variant invariants with SEP-047.
- Should unqualified construction be allowed when the expected type is
  known (`let s: Shape = Circle { radius: 1.0 }`)?

## Status

Proposed. The grammar reserves `union_declaration`; no compiler stage
implements it.

## See also

- [Union Type Patterns](043-union-type-patterns.md)
- [GADTs](050-gadts.md)
- [Records](016-records.md)
- [Match](015-match.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
