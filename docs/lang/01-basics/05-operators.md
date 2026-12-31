# Operators

**Status: implemented.** See [SEP-004](../../proposals/004-operators.md).

Arithmetic operators include `+`, `-`, `*`, `/`, `//`, `%`, and `**`. Comparisons include
`==`, `!=`, `<`, `<=`, `>`, and `>=`. Boolean expressions use `and`, `or`, and
`not`. Bitwise operators and compound assignments are part of the language
surface.

Floating-point comparisons follow IEEE 754. NaN is different from every number
and from itself, so `x != x` is true only when `x` is NaN. Every other
comparison with NaN is false. `<`, `<=`, `>`, and `>=` take two numbers of one type,
two strings, or two characters; see [the order of strings](04-strings.md#order). They
also take two tuples of such values, and two objects of a class
[with `compare`](../03-advanced/02-protocols.md#order).
`+`, `-`, `*`, and `/` also take two objects of a class with
[the method](../03-advanced/02-protocols.md#arithmetic), such as `add`.
Strings have no `+`: put them together with a template, as in `` `{a}{b}` ``, or with
`join`.

**Chained ordered comparisons are implemented** (see
[SEP-032](../../proposals/032-chained-comparisons.md)). Chains such as
`low <= value < high` compare adjacent operands, evaluate each operand once
from left to right, and stop at the first false comparison. Only `<`, `<=`,
`>`, and `>=` can be chained; equality, membership, and identity comparisons
remain binary. See
[`09-chained-comparisons.sl`](../../examples/01-basics/09-chained-comparisons.sl).

Use `in` or `not in` to test membership, for example `2 in [1, 2]` or
`'é' in 'café'`. On a map, `in` tests the keys. A literal on either side takes the
type that fits the other: `[1] in rows` works for a `list[list[int64]]`, and `id in [1, 4]` for an
`int64`. With a range, `id in 0..10` is true for the numbers that a `for` loop over it visits, so not
for 10. An object
answers with its method [`contains`](../03-advanced/02-protocols.md#iteration). Use `is` and `is not` for
reference identity or to check whether an optional value is `None`. Where it is not `None`, the name
[can be used as the value](03-values.md#test-for-none). With a type on the right, `is` tests the
member a union holds: `value is Point` is true when `value` holds a `Point`, and
narrows `value` in the code the test guards. See
[Test a Member With `is`](../02-intermediate/07-match.md#test-a-member-with-is).

`==` and `!=` compare tuples element by element, and records, options and
union values by content. Lists, arrays, sets, maps and [ranges](../02-intermediate/02-ranges.md) also compare by content:
`[1, 2] == [1, 2]` and `{1, 2} == {2, 1}` are true. Lists and arrays compare in
order; sets and maps ignore order. Use `is` to test whether two names refer to
the same collection. Two objects of a class are equal when they are the same object,
or when the method `equals` of the class says so: see
[Equality and hashing](../03-advanced/02-protocols.md#equality-and-hashing).

An `Option` or a union also compares with a value that it can hold: `u == 3` is true only when `u`
holds an `int32` equal to `3`. For `None`, or a value of another type, it is false. A type
that `u` can never hold is error `E0300`. The same rule finds values in collections, as
in `3 in values`. See
[`15e-union-members.sl`](../../examples/03-advanced/15e-union-members.sl).

```sigil
fn main() -> None:
    let value: int32 = 10
    let doubled = value * 2
    let is_large = doubled >= 20
    if is_large:
        print('large')
```

`/` returns a floating-point quotient for real operands. `//` rounds down,
and a nonzero integer `%` remainder takes the divisor's sign: `-7 // 2`
is `-4` and `-7 % 2` is `1`. Integer `/=` keeps an integer result by rounding
toward zero. Both `>>` and `>>=` zero-fill, including for signed values.
Byte compound shifts accept counts from `0` through `31` and trap if the
result cannot fit back into a byte.

Assignment operators include `=`, `+=`, `-=`, `*=`, `/=`, `//=`, `%=`, and
`**=`. `:=` is also an expression with the value it assigns, so
`(x := 5) > 3` changes `x` and compares it. `x++` and `x--` change `x` by one
and give its old value. See
[`04-operators.sl`](../../examples/01-basics/04-operators.sl) for the full
surface. Integer `**=` traps on a negative exponent or when the result does
not fit the target, like `**`.

List, set, map, tuple and record literals beside `==` take the type of the other side too:
`rates == [1, 0.5]` works for a `list[float64]`.

A numeric literal operand takes the type of the other operand, as it would in
a declaration: with `count: int64`, `count + 1`, `count == 0` and `count += 1`
all use `int64`. An integer literal takes any integer or float type, and a
float literal any float type. Arithmetic made only of
literals does the same, with bit and shift operators too: `count == -6 + 0`, `count & (6 | 1)`
and `let big: int64 = 1 << 40` work. The value must fit, so `small + 300` is an error
for an `int8`. The same holds for a result, an argument, an arm of a choice and a value beside
others in a collection: `[count, 2147483647 + 1]` is a `list[int64]`. In a `Union[int8, string]`,
`127` is an `int8`. A shift between literals runs in the width of that type: `let top: int8 = 1 << 7`
is `-128`, and a count of `8` or more is an error. A float literal next to an integer still needs a cast. A `byte`
does not take integer literals: `b + 1` works because byte arithmetic promotes
to `int32` (see [casts](09-casts.md)), but a comparison needs a byte literal or a
cast, as in `b == b'\x05'` or `int32(b) == 5`.

The same rule applies to a ternary or a `match` when every possible result is
a numeric literal, including a signed one. For example, with `x: float64`,
`(positive ? 1.0 : -1.0) / x` uses `float64` for both choices. Each result
must fit, even if its branch never runs. Parentheses leave the rule unchanged.
A variable or an explicit cast in a branch keeps its own type.

## When an operation has no result

An integer overflow, a division by zero, a wrong shift count or a cast of a value
that does not fit stops the program. It keeps the output printed before, and says
what failed and where:

```sigil
fn share(total: int32, people: int32) -> int32:
    return total // people

fn main() -> None:
    print(share(10, 5))
    print(share(10, 0))
```

This prints `2`, and then on standard error:

```text
Runtime error: division by zero
  --> share.sl:2:18
```

The exit status is not zero. A float division by zero does not stop the program: it
gives `inf`, `-inf` or `nan`.

Calls that go too deep, such as a function that always calls itself, end the program
with `Runtime error: stack overflow`, without a position.

## Choose between two values

`condition ? first : second` evaluates only the branch that it selects:

```sigil
fn main() -> None:
    let count = 3
    print(count == 1 ? 'one' : 'many')
    let setting = count > 2 ? count : 'none'
    print(setting is int32)
```

This prints `many` and `true`. Branches of different types make a
[union](../02-intermediate/07-match.md#match-a-union-member), so `setting` is a
`Union[int32, string]`. Numbers promote to one type, as in arithmetic, and a
`None` branch makes an `Option`.

## Optional access and fallback

**Status: implemented.** See [SEP-033](../../proposals/033-surface-ergonomics.md).
`value?.member` accesses a member only when `value` is present. Method
arguments and defaults are not evaluated for `None`; optional results are
flattened. `value ?? fallback` unwraps one optional layer and evaluates the
fallback only for `None`. After a test such as `if value is None: return`, neither is needed.

Both operators work with [effects](../04-expert/01-effects.md). The receiver,
the arguments, the method body, and every operand of a `??` chain can
suspend. Arguments and fallbacks that would not run without effects still do
not perform. See the
[SEP-033 effect integration notes](../../proposals/033-surface-ergonomics.md#effect-integration)
for the guarantees and for related limits in effect lowering.

[Previous: Strings](04-strings.md) | [Basics](README.md) | Next: [Control flow](06-control-flow.md)

Designed in: [SEP-004: Operators and Assignment](../../proposals/004-operators.md), [SEP-032: Chained Comparisons](../../proposals/032-chained-comparisons.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md).
