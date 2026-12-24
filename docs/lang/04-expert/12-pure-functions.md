# Pure Functions

**Status: implemented.**

A pure function depends only on its arguments and leaves no trace: calling it
twice gives equal results, and not calling it changes nothing else. Write
`pure` before `fn` and the compiler checks it.

```sigil
pure fn total(prices: list[int64]) -> int64:
    let sum: int64 = 0
    for price in prices:
        sum += price
    return sum
```

The local `sum` can change. What the function may not do:

| A pure function cannot | Error |
|---|---|
| print, read the keyboard, or use files, the network, time or the environment | `E0390` |
| change a variable of the module | `E0390` |
| change a parameter, or something inside it | `E0391` |
| read a module variable that some code changes | `E0392` |

It can still fail: an overflow or an `assert` stops the program as usual.

## Calling other functions

The functions it calls do not need the word `pure`. The compiler reads them, and
the error says where the effect comes from:

```sigil
fn log(value: int32) -> int32:
    print(value)
    return value

fn square(side: int32) -> int32:
    return log(side * side)

pure fn area(side: int32) -> int32:
    return square(side)
```

```text
error[E0390]: 'area' is declared pure but calls 'square', which prints
  --> shapes.sl:9:12
  |
9 |     return square(side)
  |            ^^^^^^
  = note: 'square' calls 'log' at line 6; 'log' prints at line 2
  = help: Remove the statement, or drop `pure`
```

## Parameters are read-only

A list, map, set, array or object that the function receives belongs to the
caller. To change it, copy it first:

```sigil
pure fn sorted(values: list[int64]) -> list[int64]:
    let copy = [...values]
    copy.sort()
    return copy
```

The rule follows the value. Another name for it, one of its elements, or a
helper that appends to it all count. The compiler decides this without running
the code, so a variable that holds a parameter in one branch of an `if` and a new
list in the other counts as the parameter. In an `if` or a loop, give the copy a
new name with `let`: assigning it to the parameter there does not help.

An early `return values` is no problem: what the function returns elsewhere can still
be a list that it fills.

Two rejections can surprise:

- A generator, a `transform` stage or a task can go on after you have its object. When
  its code changes that object later, do not put a parameter in it. Store a copy:
  `box.values := [...values]`.
- Far below a parameter, more than six fields deep or in a tree at `node.left.left`,
  the compiler sees all the parts as one. If a helper stores something there, a change
  of one part counts as a change of all of them.

A constructor can be pure too, since it fills an object that nobody else has yet.
It still cannot change a list of the module that a field has as its default.

A function that the compiler cannot see, such as a `Callable` parameter without
`& {}`, could do anything with what it gets. Giving it a parameter, or a list of the
module, counts as a change.

A method that only reads can be called on a parameter: `cart.count()` is fine,
`cart.add(item)` is not. A method can be pure as well, and then every override
of it must be: `pub pure fn area(self) -> int64`.

## Asking for a pure function

`& {}` after a callable type means that the function has no effects:

```sigil
pure fn change_all(values: list[int64], change: Callable[int64, int64] & {}) -> list[int64]:
    let changed: list[int64] = []
    for value in values:
        changed.append(change(value))
    return changed
```

`change_all(prices, lambda price => price + 1)` is accepted, and so is the name of
any function without effects. A function that prints is `E0393`. Without `& {}`, a
pure function cannot call its `change` parameter, because nothing says what the
caller will give it. The error says how to fix the type:

```text
  = help: Write the type of 'change' as `Callable[...] & {}`, or drop `pure`
```

`& {}` also works on a declaration: `fn f(x: int32) -> int32 & {}` is the same as
`pure fn f(x: int32) -> int32`. A function that returns a pure function needs
parentheses: `-> (Callable[int64, int64] & {})`.

A pure lambda can read a list that it captured. If the code around it changes that
list, the next call can give another result.

## Protocols and generic functions

A protocol can ask for a pure method. The class only needs a method without
effects; it does not repeat `pure`:

```sigil
protocol Discount:
    pure fn apply(self, price: int64) -> int64

pure fn discounted(price: int64, discount: Discount) -> int64:
    return discount.apply(price)
```

In a pure generic function, a bound such as `T: Discount` works in the same way.
When the protocol does not say `pure`, the type argument decides, and the error is
at the call that gives a type whose method has an effect. When a protocol extends
another one, or a bound joins two (`T: Discount & Named`), it is enough that one of
them says `pure`.

The caller evaluates the default of a parameter that it leaves out, so a default with
an effect makes that call an effect too, also when the method is pure.

An override of a pure generic method, such as `pure fn show[T](self, item: T)`, has to
say `pure` when it shows or calls its `item`. Each call then checks the type that it
gives.

## Showing an object

The text of a value runs the `to_string` of each object in it. So a pure function
can show an object only when that method has no effects, in its class and in every
subclass:

```sigil
class Item:
    pub name: string = 'tea'
    pub shown: int64 = 0
    pub fn to_string(self) -> string:
        self.shown := self.shown + 1
        return self.name

pure fn label(items: list[Item]) -> string:
    return `Items: {items}`
```

This is an error, because the text of the list calls `Item.to_string`, which
changes the item. Without the line that counts, `label` is pure.

The same rule holds for `equals` and `hash`, which `==`, `in`, `contains`, sets and
map keys run ([Equality and hashing](../03-advanced/02-protocols.md#equality-and-hashing)).

## Finishing a value

A pure function can finish a [`linear` variable](13-linear-and-affine.md) that it
created. It cannot finish a value that it received: its caller could not use the
value any more, which is a change.

## Finding candidates

`sigil lint` can list the functions that could be pure. The rule is off by default;
see [`pure-candidate`](../tools/linting.md#rules).

Run [`29-pure-functions.sl`](../../examples/04-expert/29-pure-functions.sl) for a
complete program.

[Previous: Shared memory](11-shared-memory.md) | [Expert](README.md) | Next: [Linear and affine variables](13-linear-and-affine.md)

Designed in: [SEP-046: Pure Functions](../../proposals/046-pure-functions.md).
