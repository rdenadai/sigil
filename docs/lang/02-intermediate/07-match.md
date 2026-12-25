# Pattern Matching

**Status: implemented.** See [SEP-015](../../proposals/015-match.md).

Use `match` to choose an action or a result based on a value, its shape, or
both. A pattern can introduce a name that is available in the guard and arm.

## Classify a Value

```sigil
fn classify(value: int32) -> string:
    return match value:
        0 => 'zero'
        1 or 2 => 'one or two'
        3..=10 as n if n % 2 == 0 => 'even in [3, 10]'
        3..=10 as n => 'odd in [3, 10]'
        _ => 'other'
```

| Input | Result | Which arm wins |
|---|---|---|
| `2` | `one or two` | The `or` pattern matches either literal. |
| `4` | `even in [3, 10]` | The range matches, binds `n`, and the guard passes. |
| `5` | `odd in [3, 10]` | The guard fails, so matching continues to the unguarded range. |
| `11` | `other` | No earlier pattern matches, so `_` catches it. |

Sigil evaluates the input once and uses the first arm whose pattern and guard
both succeed. Put specific arms first; moving the unguarded range above the
guarded one would also classify `4` as odd. `return match` returns the selected
value. A `match` statement, by contrast, uses the selected arm for its action
and discards the value.

A number pattern takes the type of the value it is matched against, as a
literal operand does. An integer such as `0` or `-3` matches any integer or
float subject, and a float such as `1.5` matches any float subject. The value
must fit the type: `300` against an `int8` is an error. Range endpoints follow
the same rule. `byte` subjects need a `byte(...)` value, not a bare literal.

The first four lines of output from
[`14-match.sl`](../../examples/02-intermediate/14-match.sl) are the results
above. The same program also matches a tuple: `(1, b)` requires its first item
to be `1` and binds its second item to `b`.

## Arms Without a Value

An arm can be an empty literal or `None`. An empty `[]` or `{}` takes the type of
the other arms. `None` makes the result an `Option` of them:

```sigil
fn report(code: int32) -> string:
    let problem = match code:
        0 => None
        404 => 'not found'
        _ => 'failed'
    return problem ?? 'fine'
```

`problem` is an `Option[string]`. Ternaries follow the same rule. See
[Empty Literals](01-collections.md#empty-literals).

## Match a Collection

List patterns can match an exact length or bind a final rest:

```sigil
match values:
    [] => print(0)
    [head, ...tail] => print(head)
    _ => print(0)
```

`[a, b]` matches exactly two elements. `[head, ...tail]` matches one or more;
`tail` is a new list, including when empty. Its elements retain any existing
frozen state. The extension is implemented under
[SEP-033](../../proposals/033-surface-ergonomics.md); see
[`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

Fixed tuple patterns can also end in `...tail` or `..._`. A fixed tuple tail
retains its fixed tuple type. For `tuple[T, ...]`, `(head, ...tail)` binds the
tail as `Option[tuple[T, ...]]`, with `None` for an empty tail, and
`(...rest,)` binds the whole tuple. Other variadic tuple patterns are not
supported. With a tuple literal as the subject, as in `match (left, right):`, a
name for one item is the value itself and not a frozen copy, unless an arm also names
the whole tuple. A `match` subject can be a `perform`; each resumed branch matches its
own value.

A final unguarded `_` arm is required unless the final arm is an irrefutable
tuple pattern or an unguarded rest-only list pattern, or the arms cover every value.
The arms of a `match` on a `Result`, a tuple, a record, a class, a union, or an
`Option` can do so together, also with patterns for the parts of the value:

```sigil
enum Why:
    Missing { name: string }
    Broke { code: int32 }

fn report(result: Result[string, Why]) -> string:
    return match result:
        Ok(text) => text
        Err(Missing { name }) => `no file {name}`
        Err(Broke { code }) => `error {code}`
```

Without the last arm the error `E0320` names the case and an arm for it:

```text
   = note: missing case: Err(Broke)
   = help: Add an arm such as `Err(Broke) => ...`, or a final `_` arm
```

A last `_` after these three arms is accepted too: you may leave it out, and you may keep it.
Only when each arm covers a whole member of a union, an `Option`, or an enum is a `_`
after all of them error `E0321`. The arms `true` and `false`
cover a `bool`, also inside a tuple or a record, and `None` covers a value of type
`None`, as in `Ok(None)`. Other literals, ranges, and guards cover
nothing: a `match` on a number or a string needs a `_`. See
[Coverage of parts](../../proposals/043-union-type-patterns.md#coverage-of-parts).

A `_` that is the whole pattern matches everything, so that arm comes last,
unless it has a guard: `_ if ready => ...`. `_ as other` matches everything too
and gives the value a name. Inside another pattern, as in
`Ok(_)` or `(1, _)`, it ignores one part of the value and may appear in any
arm. See
[the monitor's error handling](../temperature-monitor.md#3-validate-each-sensor-reading)
for a `match` on `Ok` and `Err`.

## Match a Union Member

**Status: implemented.** See
[SEP-043](../../proposals/043-union-type-patterns.md).

A type pattern `name: T` matches when a union holds a `T` and binds that member
to `name`. `_: T` matches without binding. Literal, range, record, tuple, and
list patterns select the member their shape belongs to:

```sigil
fn describe(value: Union[int32, string, Point, list[string]]) -> string:
    return match value:
        0 => 'zero'
        n: int32 if n < 0 => `negative {n}`
        n: int32 => `int {n}`
        s: string => `text {s}`
        Point { x: 0, label } => `origin {label}`
        p: Point => `point {p.x}`
        [first, ...rest] => `list from {first}`
        _: list[string] => 'empty list'
```

The arms must cover every member, or the match ends with `_`. A missing member
is error `E0320`, which lists what is missing. A guarded arm or a literal does
not cover its member. An arm whose members earlier arms already cover is error
`E0321`. `T` must be a member: `n: int64` on a `Union[int32, string]` is error
`E0322`, and a pattern whose shape fits two members, such as `(a, b)` on two
tuple members, is error `E0324`. Annotate it: `(a, b): tuple[int32, string]`.

`n: Union[int32, int64]` binds a narrower union of those members. A binding is
a copy for values and the same handle for lists, sets, maps, and objects.

These patterns also work on a value of a protocol, such as an `Error`, for the records and
classes that conform to it. Such a `match` always ends with `_`. See
[Errors and resources](../03-advanced/02-protocols.md#errors-and-resources).

In a literal of a declared union type, each element keeps its own type:
`let items: list[Union[int32, float64]] = [int32(1), 2.5]` holds an `int32` and a
`float64`. Without the declaration, both numbers would be `float64`.

An `Option` of a union adds `None` as a member:

```sigil
fn present(value: Option[Union[int64, string]]) -> string:
    return match value:
        None => 'nothing'
        n: int64 => `number {n}`
        s: string => `text {s}`
```

`Ok(v)` and `Err(e)` select the `Result` member of an `Option[Result[T, E]]`, and
together they cover it.

A union field can be matched inside a record pattern,
`Shape { at: p: Point } => ...`. In `catch`, a type pattern needs parentheses:
`catch (e: ParseError):`.

## Name a Type

**Status: implemented.** See
[SEP-048](../../proposals/048-refinement-types.md#type-aliases).

`type` gives a long type a short name, for every place that needs it:

```sigil
type Shape = Union[Point, Circle, list[Point]]

fn describe(shape: Shape) -> string:
    return match shape:
        p: Point => `point {p.x}`
        c: Circle => `circle {c.radius}`
        path: list[Point] => `path of {len(path)}`

export type Pairs = list[tuple[string, int32]]
```

`Shape` is only another name: it and the union are the same type, also in `is` and in a pattern.
`shape: Shape =>` selects every member of a larger union that `Shape` has. An error about the
union says `Shape`, and what it is.

Declare an alias at the top level of a file. It has no type parameters and cannot name itself.
For a type of its own, declare a [record](../03-advanced/01-records.md) or an
[enum](../03-advanced/08-enums.md). For a type with a condition, add `where`: that is a
[refinement type](../04-expert/15-refinement-types.md).

## Convert a Union

**Status: implemented.** See
[SEP-043](../../proposals/043-union-type-patterns.md#conversion).

A union can be used without a `match` where every member fits. A
`Union[Cat, Dog]` is an `Animal` when both classes extend it, and a `Named` when
both satisfy that protocol. Numbers widen in the same way:

```sigil
fn find(name: string) -> Union[Cat, Dog]:
    return name == 'tom' ? Cat(name) : Dog(name)

fn greet(who: Named) -> string:
    return `hello {who.name()}`

fn main() -> None:
    let found = find('rex')
    let pet: Animal = found          # both classes extend Animal
    print(greet(found))              # both have the method of Named
    let named: Named = pet.name() == 'tom' ? Cat('a') : Dog('b')
```

`pet` and `found` hold the same object, and `pet.name()` runs the method of its
own class. If one member does not fit, the error names it: `Rock, a member of
Union[Cat, Rock], does not convert to Animal`. Use a `match` to handle that
member first.

A list is a new list after a conversion, as in
[Conversion](01-collections.md#conversion). A `list[Union[Cat, Dog]]` becomes a
`list[Animal]` with the same objects.

## Match an Enum

An [enum](../03-advanced/08-enums.md) lists its own cases, called variants. A match
on one names the variants, reads their fields, and needs no final `_` when every
variant has an arm:

```sigil
fn area(shape: Shape) -> float64:
    return match shape:
        Circle { radius } => 3.0 * radius * radius
        Rect { width, height } => width * height
        Empty => 0.0
```

## Test a Member With `is`

`value is T` is true when a union holds a `T`, and `value is not T` is its
negation. Inside the code the test guards, a local name has the narrower type:

```sigil
fn size(value: Union[int32, string, list[string]]) -> int64:
    if value is int32:
        return 0
    if value is string:
        return len(value)
    return len(value)
```

After the first `if` returns, `value` is `Union[string, list[string]]`; after
the second, it is `list[string]`. Narrowing applies to `if`, `else if`, and
`else` blocks, to the code after an `if` whose block always exits, to `loop`
bodies, to the right side of `and` and `or`, to ternary branches, to the value
of a `match` arm whose guard has the test, and to the code after `assert`. An assignment to the name ends it for the code that can
run after the assignment, but not for the other branches and arms. A loop that can run again
after it drops the narrower type for its whole body. Fields, calls, and index
expressions are tested but never narrowed; bind them to a local first.

`is` on a value that is not a union, an `Option`, or a protocol value is error `E0323`. `is None`
on an `Option` narrows the name [in the same places](../01-basics/03-values.md#test-for-none); on a union it is error `E0322`, since a union
never holds `None`. A union whose class members are related by inheritance,
such as `Union[Base, Derived]`, is error `E0325`.

To compare with one value, `==` is enough: `value == 'on'` is true when `value` holds that text. In
a union with both `int64` and `float64`, `2` is the `int64`; write `2.0` to find the float.

[`15f-union-patterns.sl`](../../examples/03-advanced/15f-union-patterns.sl)
and [`15i-type-aliases.sl`](../../examples/03-advanced/15i-type-aliases.sl) run these examples.

[Previous: Decorators](06-decorators.md) | [Intermediate](README.md) | Next: [Files](08-files.md)

Designed in: [SEP-015: Match](../../proposals/015-match.md), [SEP-043: Union Type Patterns](../../proposals/043-union-type-patterns.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md), [SEP-048: Refinement Types and Type Aliases](../../proposals/048-refinement-types.md).
