# Junctions

**Status: implemented.** See [SEP-019](../../proposals/019-junctions.md).

Junctions let you apply the same operation to several alternatives or
requirements. Use `any` to ask whether at least one member passes a test, or
`all` when every member must pass. Both hold ordered values.

## Test the Same Members With `any` and `all`

```sigil
fn any_positive(values: any[int32]) -> bool:
    return values > 0

fn all_positive(values: all[int32]) -> bool:
    return values > 0

fn main() -> None:
    let candidates: any[int32] = any(1, -2, 3)
    let failing_requirements: all[int32] = all(1, -2, 3)
    print(any_positive(candidates))
    print(all_positive(failing_requirements))
```

The comparison is applied to each member: `1 > 0` and `3 > 0` are true;
`-2 > 0` is false. The `bool` return type asks Sigil to combine those results.
With `any`, at least one true result is enough, so it prints `true`. With
`all`, one false result makes the whole test print `false`.

Those are the first two lines from
[`18-junctions.sl`](../../examples/03-advanced/18-junctions.sl). The same
program also shows that `if candidates > 0` narrows `candidates` inside the
branch to `any(1, 3)` without changing the original value outside it.

## Keep the Distributed Result

Not every operation produces a single answer. The same program evaluates
`any(1, 2) + any(10, 20)` as `any(11, 21, 12, 22)`: each member of the left
operand is added to each member of the right operand. `any[int32]` describes
the allowed member type, regardless of how many results it holds.

A number in `any(...)` takes the type that it would take alone. With an `int64` named
`total`, `total == any(100, 200)` compares two `int64` numbers.

A result can be absent. `Option[any[string]]` holds a whole junction or `None`,
in a variable, a field, an argument or a return value:

```sigil
let labels: Option[any[string]] = tags.label()
```

## Use a Junction as a Condition

A junction becomes one `bool` where Sigil needs a `bool`: a variable, an argument
or a result of the type `bool`, the condition of an `if`, a `loop` or a ternary, the
guard of a `match` arm, and an `assert`:

```sigil
fn size(value: int32, limits: all[int32]) -> string:
    return match value:
        n if limits < n => 'above all'
        n if limits > n => 'below all'
        _ => 'between'
```

Only an `if` whose condition compares a variable with one value, as in
`if candidates > 0`, also narrows the variable. The branches of a condition with
`and` or `or`, a `loop`, a ternary and a guard see the whole junction.

## Supported Operations and Limits

These operations run once for each member and give a junction of the results:

- Arithmetic, comparisons, `not`, `and` and `or`. With two junctions, they run for
  each pair of members, and `and` and `or` always evaluate both sides.
- A call with a junction where the function expects one member. A parameter of a
  type such as `any[int32]` or `Option[any[int32]]` takes the whole junction instead. A method of a
  collection or a string works the same way: `[1, 2].contains(any(1, 9))` gives
  `any(true, false)`.
  Each member converts to the type of the parameter as an ordinary argument does: a
  parameter of type `Union[int32, string]` or `Option[string]` takes
  `any(1, 'a')` or `any('a', None)`.
  A static method and a constructor do the same: `Door.parse(any('a', 'b'))`,
  `Door(any(1, 2))`. With a refined type, `Port(any(80, 81))` checks each member and
  gives an `any[Port]`.
  In `door.open(any(80, 81))`, both calls run on `door` itself, so it keeps what they
  write. `super.open(any(80, 81))` and a call on a value of type `T: Protocol` do the
  same.
- A call of a junction of functions or closures.
- A read of a field, and a call of a method of a class, a protocol or a collection:
  `users.name`, `users.address.city`, `words.len()`.

`values[0]` reads one member and `for value in values` visits them in order. Both
give a junction with one member. An index with no member stops the program:
`Runtime error: junction index 7 out of range for length 3`.

`teams.size := 0` writes the value to the field of each member, and
`teams.size += 1` changes each one. The right side runs once. `values++` changes a
variable or a field that holds a junction of integers.

`print`, `string(values)` and a template write a junction as `any(1, 'x')`. The
members must be numbers, strings or other simple values, or tuples of them.

An `Option[any[int32]]` holds a whole junction or `None`. Read it as any other
`Option`, with `if found is any[int32]:` or a match arm `values: any[int32] => ...`. A ternary can give one or the other to it:
`let found: Option[any[int32]] = ready ? any(1, 2) : None`.

An `any[int32]` converts to an `any[int64]`, and a junction of a class converts to a
junction of a protocol that the class follows. The new junction has copies of the
members: a write to one does not change the other.

These are errors when you compile:

- An empty `any()` or `all()` where nothing gives its type. Write
  `let none_yet: any[int32] = any()`.
- A conversion between `any` and `all`.
- A method that changes a collection, such as `lists.append(1)`. The members of a
  junction do not change.
- A write to a field of a record, and a write to one index, such as `values[0] := 1`.
- A junction on the right side of a write to a field of each member.
- An omitted default that reads another parameter or `self`, when the call runs once
  for each member.
- A call that would run a function with [effects](../04-expert/01-effects.md) once
  for each member (`E0431`). Handle the effect inside the function, or keep the
  values in a list and loop over it. The parts of a junction may perform:
  `any(perform Ask.next(1), 2)`, `values > perform Ask.next(2)`.
- A call that would start an [async function](../04-expert/02-async.md) once for each member
  (`E0382`), because nothing can await a junction of Tasks. Keep the values in a list,
  and loop over it with one Task for each value. An async function with a parameter
  such as `any[int32]` takes the whole junction, and is allowed.
- A junction with a Task in a member, such as `any(fetch(1), fetch(2))` (`E0382`), for
  the same reason.
- A call that ends a [`linear` or `affine`](../04-expert/13-linear-and-affine.md)
  variable once for each member (`E0395`).

These stop the program when it runs: a compound write to an `Option` field that
holds `None`, and a conversion to a protocol of an object that contains itself.

[Previous: Result](03-result.md) | [Advanced](README.md) | Next: [Custom literals](05-custom-literals.md)

Designed in: [SEP-019: Junctions](../../proposals/019-junctions.md).
