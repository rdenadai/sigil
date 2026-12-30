---
sep: 043
status: implemented
proposed: 2026-12-17
approved: 2026-12-17
implemented: 2026-12-17
superseded-by:
categories: [type-system]
depends-on: [015]
related: [049, 050]
---
# Union Type Patterns

> **Status:** implemented. Type patterns, `is` type tests, exhaustiveness,
> and narrowing work end to end; see [Status](#status) for known gaps in
> related features.

**Guide:** [Match a union member](../lang/02-intermediate/07-match.md#match-a-union-member). **Example:** [`15f-union-patterns.sl`](../examples/03-advanced/15f-union-patterns.sl).

## Motivation

`Union[A, B]` holds a value of one of its member types. The compiler stores the
active member's tag next to the value, so `==` and hashing already compare
member by member. There is no source form that reads the tag. A function that
receives a union can only pass it on:

```sigil
fn setting(name: string) -> (Union[int64, float64, string, bool]):
    ...

fn main() -> None:
    let timeout = setting('timeout')
    print(timeout + 1)                 # error: no '+' for a union
```

The common workarounds all lose something:

- An `Option` field per member (`as_int: Option[int64]`, `as_text: ...`) lets
  two fields be set at once, and the compiler cannot check that every case is
  handled.
- A class hierarchy needs a wrapper class for each `int64` or `string` value
  and scatters one decision over many classes.
- A `string` tag next to the value is unchecked: a typo in a tag compiles.

Real programs need the member back:

```sigil
record Click:
    x: int32
    y: int32

record Key:
    code: int32
    shift: bool

record Resize:
    width: int32
    height: int32

fn describe(event: Union[Click, Key, Resize]) -> string:
    return match event:
        Click { x, y } => `click at {x},{y}`
        Key { code, shift: true } => `shift+{code}`
        Key { code } => `key {code}`
        Resize { width, height } => `resize {width}x{height}`
```

```sigil
fn total(values: list[Union[int64, string]]) -> int64:
    let result: int64 = 0
    for value in values:
        if value is int64:
            result += value                # value is int64 here
    return result
```

This SEP adds two forms:

1. **Type patterns** in `match` arms, such as `n: int32 => ...`,
   `Point { x, y } => ...`, and `(a, b): tuple[int32, string] => ...`.
2. **Type tests**, `value is T` and `value is not T`, with narrowing of a local
   name inside the code that the test guards.

`match` checks that every member is handled. Neither form adds a new runtime
representation.

## Current state

The design builds on these facts. They were checked against `main` and the
open PR #113 (`feat/native-union-payloads`) on 2026-12-17.

- `Union[A, B]` is a type form. The analyzer stores its members sorted by name
  and removes duplicates (`UnionType` in `src/analyzer/types/composite.py`).
- A value converts into a union by choosing one member: the exact type if it
  is a member, else the first numeric member it widens to in the order
  `int32`, `int64`, `float32`, `float64`, `complex`, else the first member it
  is assignable to in sorted order.
- Each element of a literal, and each arm of a ternary or a `match`, converts
  on its own. In `let items: list[Union[int32, float64]] = [int32(1), 2.5]` the
  first element stays an `int32`; without the declaration, both are `float64`.
- The native layout is `{ i8 tag, i64 payload, inline members... }`. The tag
  is the member's index in the sorted list. Scalars, strings, collections,
  variadic tuples, and class handles live in the `i64` payload. With PR #113, records, generic
  records, fixed tuples, and options are stored inline after it.
- A `match` or a ternary whose arms have different types has their union as its
  type: `n == 1 ? 1 : 'a'` is a `Union[int32, string]`. Their order does not
  matter; [SEP-009](009-collections.md) has the rule, which literals share.
- Unions support `==`, hashing, map keys, set elements, record fields, copies,
  and conversion to a type that takes each member ([Conversion](#conversion)).
- `match` has literal, range, list, tuple, record (with rest), class, `Ok` and
  `Err`, OR, binding, and identifier patterns. Literal and record patterns
  require the subject's exact type, so none of them accepts a union subject.
- The parser requires a final catch-all arm: a bare `_`, an irrefutable tuple
  pattern, or a rest-only list pattern. A `_` anywhere in a non-final arm is
  rejected. There is no exhaustiveness check.
- `x is y` compares identity. `x is None` tests absence on an `Option`. It
  never narrows the type of `x`.
- Class patterns never downcast ([SEP-033](033-surface-ergonomics.md)).

## Syntax

### Type patterns

A type pattern is a pattern head followed by `:` and a type:

```sigil
match value:
    n: int32 => ...                    # bind the int32 member to n
    _: string => ...                   # test for the string member, bind nothing
    n: Union[int64, float64] => ...    # bind any of these members, as a narrower union
    (a, b): tuple[int32, string] => ...
    [first, ...rest]: list[int32] => ...
    Pair { left, right }: Pair[int32] => ...
```

The head can be a name, `_`, a tuple pattern, a list pattern, or a record or
class pattern. The type after `:` selects the member; the head then matches
the member's value as it would match a subject of that type.

Record and class patterns already name a type, so on a union subject they
select the member without an annotation:

```sigil
match shape:
    Circle { radius } => ...
    Rect { width, height } => ...
    s: string => ...
```

A tuple or list pattern without an annotation selects the only member it can
match. If more than one member could match, the annotation is required (see
`E0324`).

Literal and range patterns on a union subject select the member that the
literal would be stored in, using the conversion rule above:

```sigil
match value:                           # Union[int64, string]
    0 => 'zero'                        # int64 member equal to 0
    1..=9 => 'digit'                   # int64 member in range
    '' => 'empty'                      # string member equal to ''
    n: int64 => `number {n}`
    s: string => s
```

Guards, OR patterns, and `as` work as they do today:

```sigil
match value:
    n: int32 if n < 0 => 'negative'
    _: int32 or _: int64 => 'integer'
    p: Point as whole => ...
    _ => 'other'
```

### Type tests

`expression is T` is `true` when the value's active member is `T`. `is not`
negates it.

```sigil
if value is string:
    print(len(value))                  # value is string here
else if value is int64:
    print(value + 1)                   # value is int64 here
else:
    print(value)                       # the remaining members

if value is int64 and value > 0:
    print(value * 2)                   # value is int64 on the right of `and`
```

### Grammar changes

Diff against `src/parser/sigil.ebnf`:

```diff
 pattern_atom = wildcard_pattern
+             | type_pattern
              | binding_pattern
              | range_pattern
              | tuple_pattern
              | list_pattern
              | struct_pattern
              | result_pattern
              | literal_pattern
              | identifier_pattern
              | parenthesized_pattern;
+(* A pattern head followed by `:` is a type pattern. The colon never
+   follows a pattern anywhere else in a match arm, so one token of
+   lookahead decides. In a catch clause the clause's own colon follows the
+   pattern, so a top-level type pattern there must be parenthesized:
+   `catch (e: ParseError):`. Inside a record or class pattern, the first
+   colon after a field name belongs to the field: `Shape { at: p: Point }`. *)
+type_pattern = type_pattern_head, colon, type;
+type_pattern_head = identifier | placeholder | tuple_pattern
+                  | list_pattern | struct_pattern;
```

```diff
 comparison_expression = bitwise_or_expression,
                         [ ordered_comparison_operator, bitwise_or_expression,
                           { ordered_comparison_operator, bitwise_or_expression }
-                        | non_chained_comparison_operator, bitwise_or_expression ];
+                        | non_chained_comparison_operator, bitwise_or_expression
+                        | identity_operator, ( type | bitwise_or_expression ) ];
 ordered_comparison_operator = "<" | "<=" | ">" | ">=";
-non_chained_comparison_operator = "==" | "!=" | "in" | "∈" | "not" "in"
-                                | "is" | "is" "not";
-comparison_operator = ordered_comparison_operator | non_chained_comparison_operator;
+non_chained_comparison_operator = "==" | "!=" | "in" | "∈" | "not" "in";
+identity_operator = "is" | "is" "not";
+(* The right operand of `is` is a type when it starts with a type keyword
+   other than `None` (`int32`, `string`, `list`, `tuple`, `Callable`,
+   `Union`, ...), or when it is a name or generic application that resolves
+   to a type (class, record, protocol, `Option[...]`, `Result[...]`).
+   Otherwise it is an expression and `is` compares identity. `x is None`
+   keeps its meaning from SEP-004. *)
+comparison_operator = ordered_comparison_operator | non_chained_comparison_operator
+                    | identity_operator;
```

The parser keeps two rules that the EBNF does not state, with these changes:

- The final catch-all arm is no longer a parser rule. The analyzer checks it,
  with the same message, for every subject that is not a union or an `Option`.
  For those, the analyzer checks coverage instead (see
  [Exhaustiveness](#exhaustiveness)).
- `_: T` is a type test, not a wildcard. It may appear in any arm.

### Syntax alternatives

**Bare type names as patterns** (`int32 => ...`, `Point as p => ...`).
Rejected. A bare identifier pattern already binds a name: `Point => ...`
binds the subject to a new name `Point` today. Telling a type from a binder
would need name lookup in the parser, the footgun Rust has with constants in
patterns. Primitive type keywords would be unambiguous but user types would
not, so the two would behave differently.

**Type before name** (`int32 n => ...`, `Point p => ...`, as in C# and Dart).
Rejected. Sigil writes the name first everywhere else: `let n: int32`,
parameters, record fields, and `record_rest`. A second order only for
patterns is harder to learn.

**`name: Type`** (chosen). It reads like a declaration, needs one token of
lookahead, and gives `_: T` for a test without a binding. It also extends to
tuple, list, and record heads that need an annotation.

For type tests:

**`isinstance(value, T)` builtin.** Rejected. Types are not values in
Sigil, the call would need special parsing, and a call result is a poor place
to attach narrowing.

**`value is type T` or a new `isa` keyword.** Unambiguous, but `is` already
reads correctly and the only ambiguity is a name that is both a type and a
value, which the analyzer resolves by lookup. `x is ClassName` passes
analysis today and then fails to link, so no working program depends on the
identity reading.

**`if let n: int32 = value:`** (Rust, Swift). Rejected for now. It duplicates
`match`, and narrowing covers the common case of a local name. `value is T as
name` is not added either (see [Decisions](#decisions)).

## Semantics

### Members and flattening

Union members follow these rules:

- Nested unions flatten: `Union[int32, Union[string, bool]]` is
  `Union[bool, int32, string]`. This applies to written types, substituted
  type parameters, and inferred types (PR #116).
- Duplicates merge. `Union[string, string]` has one member.
- `Option[T]` and generic applications are ordinary members.
  `Option[Union[A, B]]` stays an `Option`; it does not flatten into the union.
- `None` is never a member. `Union[int32, None]` is error `E0300` ("Union
  cannot include None"); `Option` expresses absence.
- Two class members related by inheritance are never members of one union
  (`E0325`, see [Overlapping members](#overlapping-members)).
- Protocols and row types are never members. A protocol member is error
  `E0300` and a row member is error `E0312`
  ([SEP-030](030-row-polymorphism.md)). Their values hide the concrete type
  that the tag records.
- A collection of objects becomes a collection member of a protocol that the
  objects have: a `list[City]` fits `Union[list[Named], int32]`. The first member
  that fits is taken, and the elements are converted. The same conversion works
  between two unions, and inside `Option` and `Result` (issue #405).
- A union stores scalars, strings, lists, sets, maps, tuples, records, classes,
  `Option` values, `Task` and `TcpStream`. A callable, `Iterator`, `Result`,
  range, array, junction or pointer member is error `E0300`, whether written or inferred, as
  in `[1, lambda x: int32 -> int32 => x]`.

A type pattern or type test is resolved against the **subject member set**:

| Subject type | Member set |
|---|---|
| `Union[M1, ..., Mn]` | `M1` ... `Mn` |
| `Option[Union[M1, ..., Mn]]` | absence (`None`), `M1` ... `Mn` |
| `Option[T]`, `T` not a union | absence (`None`), `T` |
| any other type | not allowed (`E0323`) |

The type `T` in `n: T` or `x is T` must be one member, or a union whose
members are all members of the subject. Otherwise it is error `E0322`. A
subclass of a class member is not a member: patterns never downcast, as in
SEP-033.

### Matching

Arms are tried in source order. An arm matches when:

1. its type test succeeds: the active member is the selected member, or one
   of the selected members for a union type;
2. its head pattern matches the member's value, as it would match a subject
   of the member type; and
3. its guard, if any, is `true`.

The guard runs after the bindings, as today. The subject runs once.

On an `Option` subject, the `None` literal pattern matches absence, and a type
pattern for `T` matches presence. On a union subject, a `None` pattern is
error `E0322`: a union has no `None` member. An empty `Option[T]` member is
matched by `o: Option[T]`, and the arm tests `o` inside:

```sigil
match value:                           # Union[Option[int32], string]
    o: Option[int32] => o is None ? 'missing' : 'number'
    s: string => s
```

### Exhaustiveness

For a union or `Option` subject, the analyzer checks that the arms cover every
member of the subject member set. Coverage is per member, not per value:

- An arm **covers** a member when it has no guard and its pattern is
  irrefutable for that member. Irrefutable forms are `x: M`, `_: M`,
  `x: Union[..., M, ...]`, a record or class pattern whose field patterns are
  all names or `_`, an irrefutable tuple or rest-only list pattern of that
  member, a bare name, and `_`. An OR pattern covers what its alternatives
  cover.
- Literal, range, and guarded arms never cover a member, with two exceptions:
  on an `Option` subject, `None` covers absence, its only value, and `true` and
  `false` together cover a `bool`.
- A missing member is error `E0320`, which lists every missing member. A
  final `_` arm covers all remaining members.
- An arm that cannot match because earlier arms cover every member it could
  select is error `E0321`. This includes a final `_` after full coverage, to
  match the existing rule that an arm after an irrefutable pattern is an
  error.
- A `match` statement and a `match` expression follow the same rule.

For a `bool`, a `Result`, a tuple, a record, or a class, the arms can cover every
value [together](#coverage-of-parts). For every other subject type, the existing rule
stays: the final arm must be a catch-all.

### Coverage of parts

Arms that look inside a value cover it together when their inner patterns do. The
rule holds for the payload of `Ok` and `Err`, for the value of an `Option`, and for
the fields of a variant, a record, or a class and the items of a tuple, at any depth:

```sigil
match read(path):                                # Result[string, Why]
    Ok(text) => text
    Err(Missing { name }) => `no {name}`         # These two cover `Err`.
    Err(Broke { code }) => `error {code}`

match (light, waiting):                          # tuple[Light, bool]
    (Red, _) => 'stop'
    (Green, true) => 'go'
    (Green, false) => 'nobody waits'
```

- Such a match may leave out the final `_`, and may also keep it: `_` stays the usual
  end of a match on a `Result`, a tuple, a record, or a class. `E0321` keeps its rule,
  which is per member: an arm is dead after an arm that matches everything, or when
  earlier arms each cover the whole member or variant that it selects. Coverage of
  parts reports no dead arm.
- A pattern for a member of a union, or for a type that a protocol value can hold,
  covers only that: `(Dog { name }, _)` leaves out the cats of a
  `tuple[Union[Dog, Cat], int32]`, and the other values of a protocol need a name or `_`.
- `true` and `false` together cover a `bool`, alone and as a part. The pair
  `(true, _)`, `(false, true)` leaves out `(false, false)`.
- `None` covers a value of the type `None`, which has no other value: `Ok(None)` and `Err(_)`
  cover a `Result[None, string]`. For an `Option` it covers only the absent value.
- Other literals, ranges, guards, and list patterns other than `[...rest]` cover
  nothing, at any depth. Two equal literals are the matter of the
  [linter](036-linter.md), not of this rule.
- A variant that the type cannot have needs no arm, also inside a part: `Err(Num)`
  covers the error of a `Result[string, Val[int32]]` when the other variants of
  `Val` build other types. A variant in one part also says what the other parts can
  be. For a `tuple[Val[T], Val[T]]`, `(Num, Num)` and `(Truth, Truth)` are enough
  when no other pair has one `T`. See [SEP-050](050-gadts.md#impossible-variants).
- An incomplete match is error `E0320`, and the error writes a missing case as a
  pattern: `Err(Broke)` or `(Green, false)`. A match that ends with no `_` is `E0376`
  only when no pattern can name what is missing: on a number, a string, a list, a
  protocol value, or a tuple, record, or class where such parts alone are open.
- The analyzer splits the arms by the choices that they name, and all the choices
  that no arm names count as one. The work can still double with each column of a
  wide tuple. After a fixed number of steps the analyzer stops, and only arms that
  cover a member alone count: such a match can need a final `_`.

### Overlapping members

Matching reads the stored tag. It does not inspect the value to find another
member it could also fit. So:

- **Numeric members.** In `Union[int32, int64]`, `n: int64` does not match a
  value stored as `int32`, even a small one. The literal `5` is stored as
  `int32` because `int32` is a member. Programs that need "any integer" write
  `n: Union[int32, int64]`.
- **`Option[T]` and `T`.** In `Union[Option[int32], int32]`, an `int32` value
  is stored as `int32` (exact member), and an `Option[int32]` value as the
  option.
- **Base and derived classes.** In `Union[Base, string]`, a `Derived` object
  is stored under `Base`, and `b: Base` matches it with static type `Base`.
  This holds at any distance and for a generic base: with
  `class Names(Box[string])`, a `Names` is stored under `Box[string]`.
  A union with two class members related by inheritance, such as
  `Union[Base, Derived]`, is error `E0325` wherever the type is written or
  inferred: annotations, parameters, return types, fields, type arguments,
  and the result of flattening or substitution. This includes generic class
  instantiations, such as `Union[Box[int32], SpecialBox[int32]]` when
  `SpecialBox[T]` extends `Box[T]`. The tag records only the static type at
  the point of conversion, so a `Derived` object held in a `Base` variable
  would be stored as `Base`, and no test could tell the user's intent. Write
  the base class alone, or use separate unrelated classes. Dynamic class tests
  are [future work](#future-work).
- **Generic members.** `Union[Box[int32], Box[string]]` has two members. The
  pattern `Box { value }` is ambiguous there (`E0324`); write
  `Box { value }: Box[int32]`.

### Conversion

A union value converts to a type when each of its members converts to that type
by itself. The compiler tests each member as it tests a single value, so the
result can be:

- the base class of all members: a `Union[Cat, Dog]` is accepted as an `Animal`;
- a protocol that each member satisfies, also a generic protocol such as
  `Boxed[int32]` and a protocol of the language such as `Stringable`;
- a wider number: a `Union[int32, float32]` is accepted as a `float64`, but a
  `Union[int64, float32]` is not accepted as a `float32`;
- a union that takes each member, so a `Union[Cat, Dog]` is accepted as a
  `Union[Animal, string]`;
- an `Option` of any of these.

The rule is the same for a stored union and for a ternary or a `match` whose
arms have different types, and it applies in every place that takes a value of a
declared type. An arm can also hold a protocol value there, although a protocol is
not a member of a union: `let who: Named = first ? named : Dog('rex')`. When a member does not convert, the program is rejected, and the
note of the error names that member:

```text
error[E0300]: Cannot assign Union[Cat, Rock] to Animal
  = note: The declaration requires Animal. Rock, a member of Union[Cat, Rock], does not convert to Animal
```

The conversion reads the tag once. The result has no tag, or has the tag of the
new union, and it holds its own reference to the object: a change through the new
name is visible in the object that the union holds. A record becomes a protocol
value as a copy, as it does without a union. The object keeps its class, so a
method that `Dog` overrides runs from an `Animal`. In a wider union, `is` and
`match` see the member that took the value: a `Dog` in a `Union[Animal, string]`
is an `Animal`.

Three places keep their own rule. A row type takes only records, so it rejects a
union ([SEP-030](030-row-polymorphism.md)). A type argument with a bound, as in
`fn show[T: Named](value: T)`, must be a type that has the methods, and a union has
none: write `show[Named](found)`. The fallback of `??` has the type of the `Option`
payload.

A junction does not hold a union. `any[Animal]` takes a `Union[Cat, Dog]` as a
member, which it holds as an `Animal`.

A collection of unions follows [SEP-009](009-collections.md#implicit-conversion),
as any other collection does. A `list[Union[Cat, Dog]]` in a place for a
`list[Animal]` gives a new list that holds the same objects.

### Comparison

`==` and `!=` take an `Option` or a union on one side and a value that it can hold on the other, in
either order:

```sigil
person.get('age') == 41            # Option of a union, as `Json` of std.formats.json
41 != person.get('age')
config.get('tags') == ['a', 'b']
```

- The result is true when the value holds that member and the two are equal. `None == 41` is
  false, a member of another type is false, and `!=` is the opposite of `==`.
- The other side converts to the type that holds it as in a declaration, so an `int32` is compared
  with the `int64` of an `Option[int64]`, an object of a subclass with one of its base class, and
  `Option[string]` with an `Option[Union[int64, string]]`. `value == None` means `value is None`
  on an `Option`.
- **A literal takes the type of the member.** `0.1` is a `float64` beside an `Option[float64]`, and
  `['a', 'b']` a `list[Json]` beside a `Json`. When the only member that is a number is a
  `float64`, `2` is a `float64` too.
- **An integer is not a float when the type holds both.** With `Union[int64, float64]`, and so with
  `Json`, `2` selects the `int64`, and a value of `2.0` is not equal to it. `2 in values` on a list
  of that type gives the same answer, and so does a `match`. Write `2.0` to find the float.
- The member decides how the values are equal: a class with its `equals`, a list by its elements. A
  `NaN` is not equal to itself.
- A type that the value can never hold is error `E0300`, whose note names the types that it can hold.
  `<` and the other comparisons need two plain values.
- A comparison with a value does not narrow the name: after `if age == 41:`, `age` keeps its type.
  `age != None` narrows it, as `age is not None` does.
- The member is read in place. Nothing is copied.

`==` was only between two values of one `Option` type until 2026-12-24. An error was considered safer,
because it makes a program say what `None` means. `==` has one answer for `None`, though: it is not 41.
And `41 in values` accepted the same two types.

### Bindings and ownership

A binding introduced by a type pattern is an immutable local of the member
type, like every match binding today. Its value is the member's value:

| Member kind | Binding |
|---|---|
| scalars, `complex`, `string` | a copy |
| records, generic records, fixed tuples | a copy of the stored value; it keeps its frozen state |
| `Option[T]` | a copy of the option; a managed payload is retained |
| `list`, `set`, `map`, `tuple[T, ...]` | the same collection handle, retained; frozen state is kept |
| classes, generic classes | the same object handle, retained |
| `x: Union[...]` (subset) | a new narrower union holding the same member value |

So a method call through a class binding changes the object that the union
holds, and a collection read through a binding sees the union's collection.
A union that is a record field holds a frozen member (record construction
freezes it), so a binding of that member is frozen too. The binding is
released when the arm ends, on every exit: fallthrough, `return`, `break`,
`continue`, and an effect `abort`.

### Type tests

`e is T` and `e is not T`:

- `e` is any expression. It runs once.
- The result is `bool`.
- `T` follows the member rules above. A union `T` tests "any of these
  members".
- On an `Option` subject, `o is T` is `true` when the option is present and
  its value is `T` (or, for `Option[Union[...]]`, when its active member is
  `T`).
- `e is None` and `e is not None` keep their SEP-004 meaning on an `Option`
  subject: they test absence. On a union subject, including a union with
  `Option` members, they are error `E0322`: a union cannot hold `None`. The
  help text points at matching the `Option` member (`o: Option[T] => ...`)
  and testing `o` inside the arm. On other types they keep their SEP-004
  meaning.
- A junction subject is error `E0323` (see [Junctions](#junctions)).
- A subject whose static type is not a union, an `Option`, or a protocol is error `E0323`.
  [SEP-017](017-protocols.md#type-tests) has the rules for a protocol value.
  The answer would be known at compile time, and inside a generic body the
  answer would differ between specializations.

### Narrowing

A type test can narrow a **local name**: a `let` or `const` binding, a
parameter, or a match binding. Fields (`self.value`), index expressions, and
calls are tested but never narrowed; bind them to a local first, or use
`match`.

The narrowed type is the selected member, or the narrower union for a union
`T`. The negative type is the subject member set without the selected
members: one member gives that member's type, more give a union. On an
`Option[Union[...]]`, the negative type stays an `Option` of the remaining
members.

A **test for `None`** narrows a local `Option[T]` in the same way: `x is not None`,
`x != None`, and the other order `None != x` have the positive type `T`. For `x is None`
and `x == None`, `T` is the negative type. Where `x` is `None` it stays an `Option[T]`.
An `Option[Union[...]]` becomes the union, and an `Option[Option[T]]` an `Option[T]`,
which the next test can narrow again.

```sigil
fn title(folder: Option[Folder]) -> string:
    if folder is None:
        return 'nothing'
    return folder.name                 # `folder` is a Folder here
```

Where a narrowed type applies:

| Form | Positive type in | Negative type in |
|---|---|---|
| `if x is T:`, `if x is not None:` | the `if` block | each `else if` condition and block, and `else` |
| `if x is T:` whose block always exits | | the statements after the `if` in the same block |
| `loop x is T:` | the loop body | after the loop, when it has no `break` |
| `a and b` | `b` | |
| `a or b` | | `b` |
| `not a` | swaps positive and negative | |
| `c ? t : f` | `t` | `f` |
| `pattern if x is T => value` | the value of the arm | |
| `assert x is T` | the statements after it in the same block | |

"Always exits" means every path in the block ends in `return`, `break`,
`continue`, or an effect `abort`. Parentheses are transparent. A guard says
nothing to the arms after it: they also run when its pattern did not match.

Narrowing ends:

- **With its block.** What a `try`, a `catch`, a `finally`, a loop body or a branch says about `x`
  holds only there, also when the rest of that block always exits.
- **On assignment.** After `x := ...` or a compound assignment, `x` has its
  declared type again in the code that can run after it. An `else`, the other
  arms of a `match`, and the code after a block that always exits cannot, so
  `x` keeps its narrower type there.
- **Where paths meet.** After an `if`, a `match`, a `? :` or a `try`, `x` is still
  narrowed only if no path that reaches that point assigned it. What the body of
  a `try` assigns counts for its `catch` and `finally`, because an error can
  leave the body at any point. What a condition or a guard assigns counts for
  every branch and arm after it.
- **In loops.** If a path of the body that comes back to its start, by its end or by
  `continue`, assigns `x`, then `x` has its declared type in the whole loop and
  after it, because the next iteration may see the new value. An assignment on a
  path that leaves by `break` counts only after the loop, and one on a path that
  always leaves the function counts nowhere else. A `for` reads its source once,
  before the body, so there `x` still has the narrower type.
- **Closures.** Closures capture by value and cannot assign a captured name
  ([SEP-007](007-functions.md)). A lambda or local function created inside the
  narrowed region captures the narrowed value and keeps the narrowed type. A
  closure created before the test does not.
- **Effects.** A `perform` inside the region does not end narrowing, because the
  handlers of the callers cannot assign a local of this function. A clause of a
  `handle` in the function itself can: `x` then has its declared type in the
  computation, in the clauses, and after the `handle`.

```sigil
fn label(start: Option[Folder], limit: int32) -> string:
    let folder = start
    if folder is None:
        return 'nothing'
    if folder.size > limit:
        folder := None                 # an Option again, in this block
    else:
        return folder.name             # still a Folder: the assignment did not run
    return folder?.name ?? 'too big'   # an Option: only the first block gets here
```

What reads an `Option` still takes a name that is narrowed to its value, so adding a
test in front of old code does not break it:

- `x ?? y`, `x?.member`, another test for `None`, `x is T`, and a `match` with an arm for
  `None` or with a last arm for the rest see an `Option` that has a value.
- `x` converts to any place for an `Option`, as each value does.
- `print(x)` and a template write the same text.

What follows from the type of the name changes: `let y = x` declares a `T`, a call selects
the overload for `T`, and `x ?? y` on an `Option[Option[T]]` reads the inner `Option`. A
later `y := None` is error `E0300`, whose help is to declare `y` as an `Option[T]`.

A test for `None` narrows no `Option[None]`, whose value has no other type, and no `Json`:
`null` is one of its values, and its functions take the whole type. On a union, `x is None`
is an error.

Narrowing is a static fact. It does not copy or retain anything; a use of a
narrowed name reads the member from the union in place.

### Generics

A type parameter `T` in a union is an opaque member in the generic body.
`Union[T, string]` has two members, and `t: T` and `s: string` cover it.

The checks for `E0320`, `E0321`, `E0322`, and `E0324` run on the generic body
only. A specialization never adds these errors. If a specialization merges
members, for example `T = string`, both arms select the same tag and the
first arm in source order wins. If `T` is itself a union, its members flatten
into the subject, and the arm `t: T` matches any of them and binds `t` as a
`T` union.

A type pattern on a subject of type `T` (not a union containing `T`) is
`E0323`. A type switch over type parameters is a different feature.

### Records and classes

A union field can be the subject of `match` or `is`, or be matched inside a
record pattern: `Shape { at: p: Point } => ...`. A field is never narrowed.
Record patterns on a union subject follow SEP-016 and SEP-033: fields may be
omitted, `...rest` works, and generic arguments come from the selected
member. Class patterns obey visibility and bind field values.

### Option

`Option[T]` and `Option[Union[...]]` subjects use the member sets above, so
`match maybe: None => ..., n: int32 => ...` works on an `Option[int32]`, and:

```sigil
match lookup(key):                     # Option[Union[int64, string]]
    None => 'missing'
    n: int64 => `number {n}`
    s: string => s
```

`??` and `?.` are unchanged and still apply only to `Option`, or to a name that a test has
narrowed to the value of one.

### Result

A `Result` member would use `r: Result[T, E]`, and `Ok(...)` and `Err(...)`
patterns would select the only `Result` member. Unions with `Result` members
do not have a native layout yet, so this part waits for them. Catch clauses
accept parenthesized type patterns for error unions,
`catch (e: ParseError):`; the exhaustiveness rules of SEP-018 for `catch` do
not change.

### Effects

A `perform` can be a `match` subject today; each resumption matches its own
value. Type patterns work the same way:

```sigil
match perform Input.read():
    n: int64 => print(n + 1)
    s: string => print(s)
```

A handler clause can match a union argument and `resume` with any value
assignable to the operation's result union. Native support follows SEP-022:
operation results that are unions with record, tuple, or option members are
not lowered yet, so type patterns on those values wait for that work.

### Junctions

Junctions ([SEP-019](019-junctions.md)) are not unions. A junction holds
several values at once and threads operations over all of them; a union holds
one value. A type test or type pattern on a junction subject is `E0323`.

Distributing the test over the members and collapsing the result was
rejected: the answer would depend on the `any` or `all` mode, and no single
narrowed type could describe the junction afterwards. A test is also not
needed: operations on a junction already thread over each member with that
member's static type.

## Diagnostics

New codes, in the style of [SEP-034](034-structured-diagnostics.md). They use
a free block so that other work on `E0309` and later does not collide.

| Code | Meaning |
|---|---|
| `E0320` | `match` does not cover every member of a union or `Option`, every variant of an enum, or every case of another subject |
| `E0321` | Arm can never match: earlier arms cover every member it selects |
| `E0322` | Type is not a member of the subject; also `is None`, `is not None`, and a `None` pattern on a union subject |
| `E0323` | Type test on a subject that is not a union, `Option`, or protocol value (includes junctions and type parameters) |
| `E0324` | Ambiguous member: annotate the tuple, list, or generic record pattern |
| `E0325` | Union has two class members related by inheritance, or a refinement type and a type that converts with its base ([SEP-048](048-refinement-types.md)), wherever the type is written or inferred |

A plain use of a union where a member is expected stays `E0300`. Its help
text should suggest `match` or `is`. Two examples:

```text
error[E0320]: match does not cover every member of Union[Point, int32, string]
  --> shapes.sl:12:12
   |
12 |     return match value:
   |            ^^^^^
   = note: missing member: string
   = help: add an arm such as `s: string => ...`, or a final `_` arm
```

```text
error[E0322]: int64 is not a member of Union[int32, string]
  --> sum.sl:4:17
   |
 4 |     if value is int64:
   |                 ^^^^^
   = note: members are int32, string
   = help: test for one of the members
```

```text
error[E0322]: None is not a member of Union[Option[int32], string]
  --> load.sl:6:8
   |
 6 |     if value is None:
   |        ^^^^^^^^^^^^^
   = note: a union cannot hold None; absence lives in its Option members
   = help: match the Option member, `o: Option[int32] => ...`, and test `o is None` inside it
```

```text
error[E0325]: Union[Base, Derived] has class members related by inheritance
  --> zoo.sl:9:14
   |
 9 |     let pet: Union[Base, Derived] = Derived()
   |              ^^^^^^^^^^^^^^^^^^^^
   = note: Derived extends Base
   = help: use Base alone, or members that are not related by inheritance
```

## Runtime model

No new runtime ABI is needed beyond the layout of PR #113.

- **Tag test.** A test reads field 0 of the union (`i8`) and compares it with
  the member's index. A union `T` compares with a set of indices. A sequence
  of unguarded arms may lower to one LLVM `switch` on the tag; guarded arms
  test in order. Source order decides in both cases.
- **Payload.** The member value comes from the `i64` payload or its inline
  field, through the existing `_union_member_value` helper. A subset union
  binding uses the existing union to union conversion
  (`_map_union_value`).
- **Option subjects.** The option's presence flag is tested first, then the
  inner tag.
- **Class members.** Only the tag is read. There is no vtable access, because
  patterns select members and never downcast. Unions with related class
  members do not exist (`E0325`), so the tag is always enough.
- **Generics.** Each specialization has its own concrete union and tag
  numbers; members that merge share one tag.
- **Cost.** One byte load and one compare per tested arm, or one `switch`.
  No allocation. A binding of a managed member costs one retain and one
  release, the same as any other binding.
- **Narrowing** emits no code at the test site. Each use of the narrowed name
  extracts the member from the union.

## Edge cases

- `n: int32 or n: int64` is an error: OR alternatives must bind the same
  names with the same types. Use `n: Union[int32, int64]`.
- `not value is string` parses as `(not value) is string`, as with
  `is None` today. Write `value is not string`.
- `x is any[int32]` names a junction type, which is never a union member
  (`E0322`); `x is any(1, 2)` stays an identity comparison.
- A type pattern inside `let` destructuring is not allowed: `let` needs an
  irrefutable pattern, and a type pattern is refutable on a union.
- A union with one member, such as `Union[string]`, is covered by `s: string`.
- In `catch`, `catch e:` keeps its meaning; a type pattern needs parentheses.
- The right operand of `is` is looked up in the normal scope order. If the
  name resolves to a value, `is` compares identity as before.

## Compatibility

No program that compiles and runs today changes meaning:

- `name: Type` patterns, `_: Type`, and `e is T` with a non-`None` type were
  parse errors, analysis errors, or link errors. `p is ClassName` passes
  analysis today and fails to link; it becomes a type test.
- The final catch-all rule moves from the parser to the analyzer with the
  same message. It is relaxed only for union and `Option` subjects whose arms
  cover every member.
- `x is None` keeps its meaning on `Option` and non-union subjects. On a
  union subject it becomes error `E0322`. It was always `false` there,
  because a union cannot hold `None`, so the test was a bug.
- A union with two class members related by inheritance becomes error
  `E0325`. Such programs passed `--check` but crashed codegen when a
  `Derived` value converted into the union.
- Flattening nested unions accepts assignments that were rejected and changes
  how such types print in diagnostics. Nested unions failed in codegen.
- Member selection on conversion into a union does not change.

## Alternatives considered

- **Declared tagged unions.** [SEP-049](049-sum-types.md) adds them as
  `enum Shape: Circle {...}`. An enum names variants instead of types,
  so two variants can carry the same payload type, but it is a separate
  nominal feature. It reuses the coverage checks of this SEP.
- **Value-level exhaustiveness** for numbers and strings, so that `0..=9` and the
  ranges around it cover an `int32`. Rejected for now: such a match reads better with
  a last `_`. It can be added later without breaking programs, because it only accepts
  more. Coverage by value holds for `bool`, whose two values have names.
- **Dynamic class tests** through an ancestry table in each vtable, so that
  `d: Derived` matches a `Derived` object stored as `Base`. Rejected for this
  SEP: it changes the vtable layout of every class, and it is a downcast,
  which Sigil does not have elsewhere. See [Future work](#future-work).
- **Value-based numeric matching** (`n: int64` also matches an `int32` member
  that fits). Rejected: it hides which member is stored and breaks the rule
  that one arm selects one tag.
- **`None` as a union member**, or `None` matching an empty `Option`
  member. Rejected: a union cannot hold `None` (PR #116), and `Option`
  expresses absence. Two spellings of absence in one value would make `None`
  patterns ambiguous.
- **Warnings instead of `E0320`.** Rejected: a missing member is a bug that
  the type system can prove, and a final `_` states the intent to ignore it.

## Decisions

The open questions were settled on 2026-12-17:

1. **Downcasts.** Deferred to a future SEP. Type patterns and type tests read
   the stored tag only.
2. **`e is T as name`.** Not added. Use `match` with a type pattern, or bind
   the expression to a local name first. It can be added later without
   breaking programs.
3. **Narrowing on `Option`.** A test for `None`, such as `if o is not None:`,
   narrows a local `Option[T]`: see [Narrowing](#narrowing).
   Compatibility note: until 2026-12-25 it did not, because narrowing changes the
   type of `o` in existing blocks. The change (issue #620) altered the meaning of no
   program of the standard library, the examples or the tests, because what reads
   an `Option` still takes the narrowed name.
4. **`None` in unions.** `None` is never a union member, and `Option` covers
   absence. `e is None`, `e is not None`, and a `None` pattern on a union
   subject, including one with `Option` members, are error `E0322`, with help
   to match the `Option` member and test inside it. On `Option` subjects,
   `is None` and the `None` pattern keep their meaning.
5. **Related class members.** A union with two class members related by
   inheritance, including generic class instantiations, is error `E0325`
   wherever the type is written or inferred, not only where it is tested.

No open questions remain.

## Future work

- **Downcasts:** dynamic class tests (`x is Derived` on a `Base` value) with
  class ancestry at runtime. This changes the vtable layout.
- **`e is T as name`:** a binding form for expressions that cannot be
  narrowed, if `match` proves too heavy in practice.

## Prerequisites and related gaps

These were the gaps when the design was written (2026-12-17). The prerequisites
and the three crashes are fixed. Union effect results work since SEP-022 was
completed. The other items marked "left out" are still rejected.

- **Prerequisite:** PR #113, native storage for record, generic record,
  tuple, option, class, and generic class members.
- **Prerequisite:** flatten nested unions in the analyzer and codegen, and
  reject `None` as a union member (PR #116).
- Unions with class members related by inheritance crash codegen when a
  `Derived` value converts to `Union[Base, Derived]` (llvmlite store type
  mismatch, seen on PR #113). `E0325` rejects these unions in the analyzer,
  so codegen never sees them.
- A union member that is a generic record specialization constructed nowhere
  else in the program crashes codegen (`KeyError` on the layout name, seen on
  PR #113).
- An unparenthesized union return type, `-> Union[int32, string]`, crashes
  the parser (`KeyError: 'UNION'`) on `main`. Examples write
  `-> (Union[...])`.
- Left out: `Result` members (no native layout).
- Left out: effect operation results that are unions with record, tuple, or
  option members (SEP-022 follow-up, listed in SEP-033).
- Left out: junction, protocol, and function members. Type patterns treat
  any member that has a layout as a tag, but this SEP does not add layouts.

## Implementation plan

Each stage lands as its own change with tests.

1. **Parser.** Parse `type_pattern` in `src/parser/matching.py` and a type
   operand after `is` and `is not` in `src/parser/expressions.py`. Add AST
   nodes for type patterns and type tests. Stop counting `_: T` as a
   wildcard. Move the final catch-all check to the analyzer. Require
   parentheses for top-level type patterns in `catch`. Update
   `src/parser/sigil.ebnf` and run `tests/test_examples.py`.
2. **Analyzer: types and diagnostics.** Compute the subject member set,
   resolve pattern types (`E0322`, `E0323`, `E0324`, `E0325`), type literal,
   range, record, class, tuple, and list patterns against the selected
   member, and type the bindings. Type `is` and reclassify a name operand
   that resolves to a type. Add JSON diagnostics tests for each code.
3. **Analyzer: exhaustiveness.** Per-member coverage, `E0320` and `E0321`,
   OR patterns, guards, generic bodies, and the moved catch-all rule for
   other subjects.
4. **Analyzer: narrowing.** Flow facts on local symbols for `if`, `else if`,
   `else`, early exits, `loop`, `and`, `or`, `not`, ternaries, and `assert`;
   invalidation by an assignment on each path that goes through it; closures created in a narrowed
   region.
5. **Codegen.** Tag tests and `switch` lowering, payload extraction, subset
   union rebinding, `Option` presence tests, narrowed reads, and binding
   release on every arm exit.
6. **Native tests.** One test per member kind (scalars, `complex`, `string`,
   `list`, `set`, `map`, record, generic record, tuple, option, class,
   generic class), guards, nested patterns, record field unions, narrowing
   with assignment, loops, and closures, `perform` subjects, and early exits
   from arms. ASan tests for bindings of managed members released on
   `return`, `break`, `continue`, and `abort`.
7. **Docs.** Add the coverage program, a section in
   [the match guide](../lang/02-intermediate/07-match.md), and update this
   SEP's status.

### Coverage program

`docs/examples/03-advanced/15f-union-patterns.sl` covers the feature and runs
natively. The design sketch was:

```sigil
record Point:
    x: int32
    y: int32

class Sensor:
    pub id: int32

    fn new(id: int32):
        self.id = id

fn describe(value: Union[int32, string, Point, Sensor]) -> string:
    return match value:
        0 => 'zero'
        n: int32 if n < 0 => `negative {n}`
        n: int32 => `int {n}`
        s: string => `text {s}`
        Point { x, y } => `point {x},{y}`
        Sensor { id } => `sensor {id}`

fn main() -> None:
    print(describe(-3))                # negative -3
    print(describe('hi'))              # text hi
    print(describe(Point { x: 1, y: 2 }))   # point 1,2
    print(describe(Sensor(7)))         # sensor 7

    let value: Union[int64, string] = 'abc'
    if value is string and len(value) > 2:
        print(value)                   # abc

    let maybe: Option[Union[int64, string]] = None
    let kind = match maybe:
        None => 'none'
        _: int64 => 'number'
        _: string => 'text'
    print(kind)                        # none
```

## Status

Implemented on 2026-12-17 in the parser, analyzer, and codegen, with native
tests under ASan and the coverage program above.

- Arms lower to one tag compare chain per arm, in source order. A single
  `switch` for runs of unguarded arms is not used.
- In direct code, entering a narrowed region reads a single member once into
  a borrowed view. A name narrowed to a smaller union, and any narrowed read in
  code that continuation lowering rewrites, takes the member where it is read.

- Tests for `None` narrow since 2026-12-25, with
  [`03b-optional-values.sl`](../examples/01-basics/03b-optional-values.sl) as the example.
  `--verify` follows them too.

## See also

- [Match](015-match.md)
- [Records](016-records.md)
- [Result and Try](018-result-and-try.md)
- [Junctions](019-junctions.md)
- [Generics](021-generics.md)
- [Algebraic Effects](022-effects.md)
- [Surface Ergonomics](033-surface-ergonomics.md)
- [Structured Type Diagnostics](034-structured-diagnostics.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked union type patterns to match expressions and related sum type designs.

### Update — 2026-12-30

- Put the current narrowing rule first in decision 3.
