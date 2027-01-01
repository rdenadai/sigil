---
sep: 049
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-23
superseded-by:
categories: [type-system]
depends-on: [015]
related: [016, 043, 050]
---

# Sum Types

> **Status:** implemented. Declarations, generics, recursive enums, matches,
> modules, and effects work end to end; see [Status](#status) for the limits.
> Prerequisite of [SEP-050](050-gadts.md).

**Guide:** [Enums](../lang/03-advanced/08-enums.md). **Example:** [`15g-enums.sl`](../examples/03-advanced/15g-enums.sl).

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

SEP-043 lists declared tagged unions as the natural next step. `enum` was a
reserved keyword that the parser rejected, so no program used the word and the
form was free to define.

Sum types are also part of the static-guarantee story: exhaustiveness proves
at compile time that every case is handled, and pattern facts feed the
optional verifier ([SEP-055](055-static-verification.md)).

## Syntax

```sigil
enum Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 }
    Empty

enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }
```

An enum lists the variants of a closed type. A variant is a name, optionally
followed by a brace block of typed fields. An enum whose variants are all plain
names is a simple enumeration:

```sigil
enum Color:
    Red
    Green
    Blue
```

Variants have no integer value: `Color.Red` is not a number and does not
convert to one.

Field rules follow records: defaults are allowed, names are unique within the
variant, and a field holds the types that a record field holds, so no class
instance or function. A brace block has at least one field: `Empty {}` is an
error in a declaration and in an expression, so each variant has one spelling.
A brace block may take several lines and end with a comma.

An enum is declared at module scope (`E0371`), like a record, and has at least
one variant. It takes no decorator and has no methods. `export` works as for
other declarations, and an importer uses it under its own name, an alias, or a
module: `shapes.Shape.Circle { radius: 1.0 }`.

Construction is qualified by the enum name and uses record construction
syntax:

```sigil
let a: Shape = Shape.Circle { radius: 1.0 }
let b = Shape.Empty
let t: Tree[int32] = Tree.Node { left: Tree.Leaf, value: 1, right: Tree.Leaf }
```

Generic arguments are inferred from fields and from the expected type, as
for generic records ([SEP-021](021-generics.md)). `Tree.Leaf` alone needs an
expected type, or explicit arguments: `Tree[int32].Leaf`. Without either it is
the error `E0373`. The arguments may be any types, as in `Tree[Shape].Leaf`,
`Tree[Option[Shape]].Leaf`, or `Tree[T].Leaf` in a generic body. The parser reads
one name in brackets as an index, and the analyzer takes it as a type argument,
as in `Box[Item].make()` ([SEP-021](021-generics.md)).

A field default is evaluated each time a value is built without that field. A
default that needs itself this way, such as `N { next: T = T.N {} }`, directly or
through other variants and records, is the error `E0379`. A default that recurs
through a function call is not detected.

A field variant without braces (`Shape.Circle`), a call (`Shape.Circle(1.0)`),
and a spread (`Shape.Circle { ...other }`) are errors. A spread would need to
know the variant of `other`, which only a `match` knows.

Patterns match variants by name, qualified or unqualified, using the record
pattern forms of [SEP-015](015-match.md) and SEP-033:

```sigil
fn area(shape: Shape) -> float64:
    return match shape:
        Circle { radius } => 3.14159 * radius * radius
        Rect { width, height } => width * height
        Empty => 0.0
```

A bare name that equals a variant of the subject's enum is a variant
pattern, not a binding. Binding such a name in that `match` is therefore
impossible; use another name.

Two names are ambiguous instead, and are the error `E0324`:

- `Rect { w }` on `Union[Shape, Rect]`, where `Rect` is both a variant and a
  record or class. Write `Shape.Rect { w }` or `Rect { w }: Rect`. The bare name
  `Rect` has no such second reading, because a record or class pattern needs its
  braces: it is the variant.
- `Wrap { on }`, the short form of a field, where `on` is also a variant of the
  enum in that field. Write `Wrap { on: other }` to bind the field, or
  `Wrap { on: Switch.on }` to match the variant.

A bare or qualified name also matches a variant that has fields, whatever they
hold: `Circle => ...` is `Circle { ..._ } => ...`. A name that is no variant is
a binding, as in every match, so a misspelled variant covers everything. When
that makes a later arm unreachable, a final `_` included, or gives the
alternatives of an `or` different bindings, the error names the misspelled one
and the variant that is close to it. `sigil lint` reports the unused binding.

Grammar in `src/parser/sigil.ebnf`:

```ebnf
enum_declaration = "enum", identifier, [ type_parameters ], colon, enum_block;
enum_block = indent, enum_variant, { enum_variant }, dedent;
enum_variant = identifier, [ lbrace, record_field_inline,
               { comma, record_field_inline }, [ comma ], rbrace ], newline;
record_field_inline = identifier, [ colon, type ], [ equal, expression ];
```

`struct_pattern` and `record_literal` accept a name with dots. An enum needs at
least one variant, and `pass` cannot name one.

## Semantics

### Value model

A sum-type value is an immutable value, like a record. Fields are
deep-frozen on construction under the same storage rules as record fields
(SEP-016). Equality compares the variant, then the fields in declaration
order. A sum type is hashable when every field of every variant is hashable.
`print` shows `Circle { radius: 1 }`, the record form, with the variant
name, and `Empty` for a variant without fields.

An enum has `to_string()` and conforms to `Stringable`
([SEP-058](058-core-protocols.md)) as a bound: `[T: Stringable]` accepts it. It
does not convert to a value of a protocol type, which holds an object or a
record (`E0305`). `<` is an error, unless the enum has [`@derive(Comparable)`](058-core-protocols.md#deriving).

Sharing follows from immutability. A collection field is a frozen copy, taken
when the variant is built. Assignment, a collection, a closure, and a field of
another variant all refer to the same cell, and no program can tell this from a
copy.

### Variants are not types (v1)

`Shape.Circle` is a constructor and a pattern, not a type. A function cannot
take a `Shape.Circle` parameter (`E0300`), and a `match` arm does not narrow the
subject's type outside its bindings. The fields of a value are read only in a
`match`. `shape is Shape.Empty` is an error too: compare with `==`, or match.
Variant types are an open question.

### Exhaustiveness

Coverage is per variant and reuses the SEP-043 checker:

- An arm covers a variant when it has no guard and its field patterns are all
  names or `_`.
- A missing variant is error `E0320`, listing every missing variant.
- An arm that cannot match is error `E0321`. This includes a final `_` after
  arms that cover every variant: it would hide the next variant that is added.
- A final `_` covers the rest.
- In a match on an `Option` or a `Union` with an enum member, the variants count
  as members: `None`, `Circle`, `Rect`, and `Empty` cover `Option[Shape]`.
- Coverage looks inside fields, tuples, and `Result`, at any depth:
  `Ok(Circle), Ok(Rect), Ok(Empty), Err(_)` needs no final `_`, and
  accepts one. See
  [Coverage of parts](043-union-type-patterns.md#coverage-of-parts).

An enum declared in another module is closed: adding a variant is a breaking
change for every exhaustive `match`, which is the point.

### Generics

`enum Tree[T]` is specialized per type argument, like generic records and
classes. The SEP-043 rule holds: coverage checks run on the generic body
once; a specialization never adds coverage errors.

### Recursive variants

A field may hold the enum itself, directly or through another enum, `Option`, a
tuple, a record, or a collection. There is no `indirect` marker, because every
value with fields is behind a pointer (see [Layout](#layout)).

Because values are immutable, a recursive value cannot point back to itself,
so reference counting reclaims every cell and no cycle collector is needed. The
last release of a long chain runs in a loop, not by recursion.

Records still reject recursive layouts (SEP-016). A record that needs
recursion can wrap its recursive part in an enum. A generic enum whose field
needs a larger type at each level, such as `A[list[T]]` inside `A[T]`, has no
finite set of specializations and is the error `E0379`, as for records.

### Layout

An enum value is one pointer to a reference-counted cell:

```text
{ count, table, tag, fields of the variant }
```

The count and the table are those of a class object, so both share the release
code. The tag is the variant's declaration index. A variant without fields is
one constant cell with the count 0: it is never copied, counted, or freed.
Variant order is not a stable ABI.

The first text of this SEP stored a non-recursive enum inline, as
`{ i8 tag, payload }`. One layout for every enum was chosen instead. An inline
payload needs the size of the largest variant everywhere the value goes, a second
code path for recursive enums, and support in each place that moves values. The
cost is one allocation per value with fields. Programs cannot observe the
layout, so an inline form for small enums can be added later.

### Relation to `Union[A, B]`, `Option`, and `Result`

- An enum is nominal and selects by variant name. `Union[A, B]` is structural
  and selects by member type. They coexist; an enum can be a member of a
  `Union[...]` and of an `Option`.
- `Option` and `Result` stay builtin. They could be written as enums, but their runtime layouts, `try`, `??`, and `?.` are already
  specified; changing them is out of scope.

### Effects and contracts

Construction evaluates field defaults with their effects, as for records
(SEP-022). An enum may declare an `invariant` per variant once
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
- [SEP-021](021-generics.md): specialization of generic enums.

Optional: [SEP-055](055-static-verification.md), which uses pattern facts as
assumptions. Sum types are complete without it.

Depended on by [SEP-050](050-gadts.md).

## Phasing

All four phases are implemented:

1. Enums with unit and field variants, qualified construction, patterns,
   exhaustiveness, equality, hashing, `print`.
2. Generic enums.
3. Recursive variants.
4. Effect operation arguments and results that are enums, with several resumes.

## Alternatives considered

- **Positional variants** (`Circle(float64)`). Deferred: named fields match record construction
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
- **`union Shape:` as the keyword.** Rejected: it differs from the type
  `Union[A, B]` only in its first letter, while the two mean different things.
  One selects by variant name, the other by member type.
- **`variant Shape:`.** It describes cases with data well, but it is less known,
  reads oddly for a plain list of names, and would reserve a new word.
- **`type Shape = Circle { ... } | Empty`.** Rejected: `type` declares
  refinements ([SEP-048](048-refinement-types.md)), and a long list of variants
  is hard to read without an indented block.
- **Two declarations**, `enum` for plain names and another word for variants
  with fields. Rejected: adding a field to one variant would then change the
  kind of the declaration.

## Deferred

Construction is qualified in v1: `Shape.Circle { radius: 1.0 }`. The following are not part of v1. None
blocks a program that is valid today, and each needs a proposal of its own:

- Variants as types (`Shape.Circle` as a parameter type), with narrowing after a type test.
- Positional variants.
- Syntax for per-variant invariants with SEP-047.
- Unqualified construction where the expected type is known (`let s: Shape = Circle { radius: 1.0 }`).

Coverage inside fields, tuples, and `Result` is no longer open: see
[coverage of parts](043-union-type-patterns.md#coverage-of-parts).

## Status

Implemented in every stage: lexer, parser, analyzer, code generation, runtime
(`src/runtime/enums.c`), formatter, linter, and modules. No new error code is
needed: enums use the families of records, matches, and generics.

Known limits:

- Equality, text, and hashing recurse into nested values, so a chain of tens of
  thousands of cells can exhaust the stack there. Building and releasing it is
  safe at any depth. A worklist for equality is not enough: a set or map in a
  field needs the result of each comparison at once, and a hash combines the
  hashes of the fields in order.
- Property tests ([SEP-054](054-property-based-testing.md)) have no builtin
  generator for enums; a test names its own.
- `@derive(Comparable)` orders the variants as the enum declares them, and then their
  fields ([SEP-058](058-core-protocols.md#deriving)).
- An enum with a type parameter in no field is accepted, as a generic record is.

## See also

- [Union Type Patterns](043-union-type-patterns.md)
- [GADTs](050-gadts.md)
- [Records](016-records.md)
- [Match](015-match.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded pattern matching as a prerequisite and related sum types to records, unions
  and GADTs.

### Update — 2026-12-30

- Marked qualified construction as the v1 rule, listed the deferred work, and linked the coverage that shipped.
