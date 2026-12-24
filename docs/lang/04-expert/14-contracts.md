# Contracts

**Status: implemented.**

A signature says which types a function takes. A contract says which values:

| Write | Where | It says |
|---|---|---|
| `requires` | first lines of a function | what the caller must give |
| `ensures` | first lines of a function | what the function gives back |
| `invariant` | after the fields of a record | what every value of the record satisfies |

```sigil
fn clamp(x: int32, low: int32, high: int32) -> int32:
    requires low <= high
    ensures low <= result <= high
    return min(max(x, low), high)

record Account:
    owner: string
    balance: int64
    invariant balance >= 0, 'an account has no debt'
```

`result` is the value that the function returns. The text after the comma is optional,
and the report of a broken clause shows it.

When many functions need the same condition for one value, give the condition a name with a
[refinement type](15-refinement-types.md).

## When a clause is false

The program stops, and says who is wrong:

```text
contract violated: requires low <= high
  --> math.sl:2:5
  caller: main.sl:14:12
  blame: caller
```

`ensures` blames the function. `invariant` shows the record literal that has the wrong
values. The checks are always on, also with `--optimize`.

When the values are written in the call, the program does not compile:

```sigil
clamp(5, 10, 1)
# error[E0401]: This call breaks the contract of 'clamp': requires low <= high
```

## Contract or `Result`

A broken contract is a bug in the program: fix the code that calls. For something that
can go wrong in a correct program, such as a file that is not there or a text that a
person typed, return a [`Result`](../03-advanced/03-result.md).

## What a clause can use

One expression of type `bool`. It can read the parameters, `self`, and constants, and
it can call [pure functions](12-pure-functions.md). It cannot print, change a value, or
perform an effect:

```sigil
fn add(cart: Cart, price: int64) -> None:
    requires price > 0 and not cart.full()   # fine when `full` only reads
    requires cart.next() < 10
    # error[E0391]: The `requires` clause of 'add' must be pure but changes its parameter 'cart'
```

If an operation fails inside a clause, such as a division by zero, the program stops and
the message adds `inside contract:` with the clause.

## When clauses run

- `requires` runs when the call has all its arguments, before the first statement.
- `ensures` runs on every return, also an early one and an `Err` that `try` returns.
  The `finally` blocks of the function already ran.
- In `ensures`, a parameter is what the caller gave, even when the body assigns to it.
  An object that the body changed shows its new state.
- `invariant` runs on every literal of the record, also one with `...other`. A record
  does not change, so its values stay correct.

An `async` function and a generator take `requires`, which runs at the call and not at
the first `await` or item. They take no `ensures`.

## Methods

An override keeps the contract of the method in the base class. It can add `ensures`, and
it cannot add `requires`, because code that calls the base does not know it:

```sigil
class Queue:
    pub fn push(self, item: string) -> int64:
        requires item != ''
        ...

class Unique(Queue):
    pub override fn push(self, item: string) -> int64:
        ensures self.items.contains(item)
        ...
```

A constructor takes `requires`, which runs before `super(...)`. It takes no `ensures`: a
class has no invariant, because its methods change the fields one at a time.

## Where no contract goes

`main`, a lambda, a method of a protocol, and a `@repr(C)` record take no clause. A
function keeps its contract when you pass it as a value or export it to C. The report
of such a call has no `caller:` line.

Run [`30-contracts.sl`](../../examples/04-expert/30-contracts.sl) for a complete program.

[Previous: Linear and affine variables](13-linear-and-affine.md) | [Expert](README.md) | Next: [Refinement types](15-refinement-types.md)

Designed in: [SEP-047: Design by Contract](../../proposals/047-design-by-contract.md).
