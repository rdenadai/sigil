# Enums

**Status: implemented.** See [SEP-049](../../proposals/049-sum-types.md).

Use an enum when a value is exactly one of several cases. The compiler knows all the
cases, so it can check that a program handles each one.

## Declare the Variants

```sigil
enum Color:
    Red
    Green
    Blue

enum Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 = 1.0 }
    Empty
```

Each line is a **variant**: a name, with fields in braces when the case carries data.
Fields have a type and may have a default, as in a [record](01-records.md). A variant
is not a number, and it does not convert to one.

Write the enum name before the variant to build a value:

```sigil
let color = Color.Red
let shape = Shape.Circle { radius: 2.0 }
let wide: Shape = Shape.Rect { width: 5.0 }   # height is 1.0
```

The type of all these values is the enum. `Shape.Circle` is not a type of its own,
so a parameter has the type `Shape`. Declare an enum at the top level of a file, with
`export` to use it from [another module](../02-intermediate/05-modules.md). An enum
needs at least one variant.

The default of a field cannot build the same variant without that field, as in
`Node { next: List = List.Node {} }`: it would never end (error `E0379`).

## Match Every Variant

[`match`](../02-intermediate/07-match.md) selects the arm of the variant and reads its
fields:

```sigil
fn area(shape: Shape) -> float64:
    return match shape:
        Circle { radius } => 3.0 * radius * radius
        Rect { width, height } => width * height
        Empty => 0.0
```

There is no `_` arm, because the three arms cover every value. Without the last one the
compiler names what is missing:

```text
error[E0320]: match does not cover every variant of Shape
   = note: missing variant: Empty
   = help: Add an arm such as `Empty => ...`, or a final `_` arm
```

This is the reason to prefer an arm for each variant over `_`: when somebody adds a
variant, each `match` that must change becomes an error. An arm that can never run,
such as a `_` after all the variants, is the error `E0321`. Arms also cover
the parts of other values: `Ok(shape)`, `Err(Missing)`, and `Err(Broke)` cover a `Result`
whose error is an enum with these two variants. A match on a `Result` can still end with `_`.

These forms work in a pattern:

| Pattern | Matches |
|---|---|
| `Circle { radius }` | a circle, and binds `radius` |
| `Circle { radius: 1.0 }` | a circle with this radius; does not cover the variant |
| `Rect { width: w, ..._ }` | a rectangle, and binds `w` |
| `Rect` or `Shape.Rect` | any rectangle, whatever its fields hold |
| `Circle or Rect` | either variant |
| `Circle { radius } if radius > 9.0` | a large circle; a guard does not cover the variant |

Inside a `match` on a `Shape`, the bare name `Empty` always means the variant. A name
that is not a variant binds the whole value, so a misspelled variant matches everything.
The compiler reports the arms after it, with the variant you may have meant, and
`sigil lint` warns about the unused name.

Two patterns could mean two things, so they are the error `E0324`:

- `Rect { width }` on a `Union[Shape, Rect]`, when `Rect` is also a record or a class.
  Write `Shape.Rect { width }` or `Rect { width }: Rect`.
- `Wrap { on }`, when `on` is a field and also a variant of the enum in that field.
  Write `Wrap { on: other }` to bind the field, or `Wrap { on: Switch.on }`.

The fields can only be read in a `match`, because another variant may not have them.
Use `==` to test for one value: `shape == Shape.Empty`.

## Describe Trees

A field can hold the enum itself:

```sigil
enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

fn size[T](tree: Tree[T]) -> int32:
    return match tree:
        Leaf => 0
        Node { left, right } => size(left) + 1 + size(right)

let tree = Tree.Node { left: Tree.Leaf, value: 'a', right: Tree.Leaf }
```

`T` is `string` here, from the field `value`. A variant without that information needs
a type from its place: `let empty: Tree[int32] = Tree.Leaf`, or `Tree[int32].Leaf`.
Any type can stand in the brackets: `Tree[Shape].Leaf`, or `Tree[T].Leaf` in a
generic function. See [generics](06-generics.md).

## Variants That Fix the Type

**Status: implemented.** See [SEP-050](../../proposals/050-gadts.md).

A variant of a generic enum can say which type it builds, after `->`:

```sigil
enum Expr[T]:
    IntLit { value: int64 } -> Expr[int64]
    BoolLit { value: bool } -> Expr[bool]
    Add { left: Expr[int64], right: Expr[int64] } -> Expr[int64]
    Equal { left: Expr[int64], right: Expr[int64] } -> Expr[bool]
    Cond { cond: Expr[bool], then: Expr[T], other: Expr[T] }
```

`Expr.IntLit { value: 1 }` is an `Expr[int64]`, always. So a tree that adds a boolean
cannot be built:

```text
error[E0300]: Expr.BoolLit builds Expr[bool], expected Expr[int64]
```

A variant without `->`, such as `Cond`, builds the `Expr[T]` that its fields give.

In a function over any `Expr[T]`, an arm knows what `T` is:

```sigil
pure fn eval[T](expr: Expr[T]) -> T:
    return match expr:
        IntLit { value } => value                    # T is int64 here
        BoolLit { value } => value                   # T is bool here
        Add { left, right } => eval(left) + eval(right)
        Equal { left, right } => eval(left) == eval(right)
        Cond { cond, then, other } => eval(cond) ? eval(then) : eval(other)
```

`eval` returns an `int64` for one tree and a `bool` for another, with no cast and no
check at run time. In the `IntLit` arm, every `T` is `int64`: also in the type of another
parameter, such as `extra: T` or `items: list[T]`, and in the pattern itself, as in
`(IntLit, other: Expr[T])`. After the arm, `T` is unknown again.

- When the type of the subject is known, only the variants that can build it need an arm.
  A `match` on an `Expr[bool]` has none for `IntLit` and `Add`; an arm for one is the
  error `E0321`. The same holds for an `Expr[bool]` inside a `Result`, a tuple, or a record.
- Each arm is compared with the type that the `match` must have. Return the `match`, or
  give the variable a type: `let result: T = match expr:`. Without one, arms of different
  types are the error `E0373`.
- A field can only use the parameters that the result type names. Another one is the error
  `E0435`, because the type of the value would not say what it is.
- In a `catch`, `E0435` also marks a variant that would tell what a type parameter is. Bind
  the whole error there, and match on it.
- In a method, only the type parameters of the method itself get a type in an arm, not
  those of its class. Let the method call a function.
- An `Expr[Age]` is not an `Expr[int32]`, even when `Age` is a
  [refinement](../04-expert/15-refinement-types.md) of `int32`.

The result type can also hold a parameter inside another type, or name it twice:

```sigil
enum Shape[T]:
    One { value: int64 } -> Shape[int64]
    Many { items: list[Shape[T]] } -> Shape[list[T]]
    Both { left: Shape[T], right: Shape[T] } -> Shape[tuple[T, T]]

fn build[T](shape: Shape[T]) -> T:
    return match shape:
        One { value } => value
        Many { items } => build_all(items)           # T is a list here
        Both { left, right } => (build(left), build(right))

fn build_all[T](items: list[Shape[T]]) -> list[T]:
    let built: list[T] = []
    for item in items:
        built.append(build(item))
    return built
```

In the `Many` arm, `T` is a list of something. Messages call that something `T.element`.
Your code cannot write this name, and a value of this type cannot leave the arm, unless it
is part of a `T`. Call a generic function, such as `build_all`, to give the type a name.

Run [`15h-gadts.sl`](../../examples/03-advanced/15h-gadts.sl) to see rules for orders
whose parts always fit together.

## Values Never Change

An enum value is immutable, as a record is. A list in a field is
[copied and frozen](01-records.md#records-in-collections-and-protocols) when the value
is built. To change something, build another value; both can share the parts that are
equal, so this is cheap even for a large tree.

- `==` compares the variant, then the fields. `<` does so with
  [`@derive(Comparable)`](02-protocols.md#derived-methods): the first variant comes first.
- `print` and string interpolation show `Circle { radius: 2 }`, or `Empty`.
- An enum whose variants have no fields can be a field of a record that derives
  [`FromJson`, `ToJson`](../std/formats/json.md#records), [`FromRow`](../std/data/sqlite.md#records), or
  [`Settings`](../std/system/settings.md#fields). It is written as the name of its variant.
- An enum can be a map key or a set element when all its fields can. For an `Expr[int64]`,
  only the variants that can build it count.
- A field cannot hold a class instance or a function, as in a record.

`==`, `print`, and hashing visit a nested value recursively, so a chain of tens of
thousands of nested values can exhaust the stack there. Building and releasing it is
safe at any depth.

Run [`15g-enums.sl`](../../examples/03-advanced/15g-enums.sl) to see shapes, a sorted
tree, and an expression simplifier.

## Enum, Union, or Class?

- An **enum** names its cases, and two cases may hold the same type of data.
- A [union](../02-intermediate/07-match.md#match-a-union-member), such as
  `Union[int32, string]`, selects by the type of the value and needs no declaration.
- A [class](../02-intermediate/04-classes.md) or [protocol](02-protocols.md) is open:
  another file can add a case. An enum is closed.
- [`Option`](../01-basics/03-values.md) and [`Result`](03-result.md) are built in; use
  them for an absent value and for an error. An enum is a good error type for `Result`.

[Previous: Row types](07-row-types.md) | [Advanced](README.md) | Next: [Expert](../04-expert/README.md)

Designed in: [SEP-049: Sum Types](../../proposals/049-sum-types.md), [SEP-050: GADTs](../../proposals/050-gadts.md).
