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

A clause has no assignment either (`E0392`), not even to a local variable, so the program
does the same with and without its clauses. An `assert` may assign.

If an operation fails inside a clause, such as a division by zero, the program stops and
the message adds `inside contract:` with the clause.

In a [worker](16-workers.md#when-a-worker-fails), both end only the worker.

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

A constructor takes `requires`, which runs before `super(...)` and cannot use `self`.
It takes no `ensures`: a class has no invariant, because its methods change the fields one at a time.

## Loops

A loop can start with what stays true in it, and with a number that shows why it ends:

```sigil
fn sum_to(n: int32) -> int64:
    requires 0 <= n
    let total: int64 = 0
    let i = 0
    loop i < n:
        invariant 0 <= i <= n
        invariant total == int64(i) * (int64(i) + 1) // 2, 'the sum of 1 to i'
        decreases n - i
        i += 1
        total += int64(i)
    return total
```

- `invariant` runs before the first test of the loop, and before each later test: after
  the body, and after `continue`. It does not run after `break` or `return`.
- `decreases` is an integer. It must be 0 or more when an iteration starts, and smaller
  after that iteration. It is optional, and a loop without it can run forever.
- Both words work in `for` and in a `loop` without a condition. Their expressions follow
  the rules of `requires`.

In a `for` over a range, the clauses can name the variable. It is then the value of the
next iteration. After the last iteration it is the first value that the loop does not
take:

```sigil
for i in 0..3:           # the invariant sees 0, 1, 2 and 3
    invariant total == i * 10
    total += 10
```

When that value does not fit in the type, as after `0..=2147483647`, the last check
leaves out the clauses that name the variable. In a `for` over a list, a string or an
iterator, a clause cannot name the variable (`E0400`): it has no value before the first
iteration and after the last one.

[Static verification](17-static-verification.md) uses these clauses to prove code with
loops.

## Recursion

A function that calls itself can say why that ends, with `decreases` and an integer that
its parameters give:

```sigil
pure fn gcd(a: int32, b: int32) -> int32:
    requires a >= 0 and b >= 0
    decreases b
    return b == 0 ? a : gcd(b, a % b)
```

The value must be 0 or more when the function starts, and smaller in each call that the
function makes to itself. Otherwise the program stops, instead of running until its memory
ends:

```text
contract violated: decreases b: the value did not get smaller
  --> main.sl:3:5
  caller: main.sl:4:25
  blame: function
```

Functions that call each other compare their values, so each of them needs a `decreases`
(`E0432`). A function without a recursion cannot have one (`E0433`).

Only a call that names the function counts. A call through a value, a method, a pipe, or a
function of another module is not compared. Neither is a call in a lambda, which can run
after the function that made it returned: it starts a recursion of its own. A method, a local function, and a function with a decorator take no
`decreases`.

## Where no contract goes

`main`, a lambda, a method of a protocol, and a `@repr(C)` record take no clause. A
function keeps its contract when you pass it as a value or export it to C. The report
of such a call has no `caller:` line.

Run [`30-contracts.sl`](../../examples/04-expert/30-contracts.sl) for a complete program,
[`30b-loop-contracts.sl`](../../examples/04-expert/30b-loop-contracts.sl) for loops,
and [`30c-recursion-contracts.sl`](../../examples/04-expert/30c-recursion-contracts.sl) for recursion.

[Previous: Linear and affine variables](13-linear-and-affine.md) | [Expert](README.md) | Next: [Refinement types](15-refinement-types.md)

Designed in: [SEP-047: Design by Contract](../../proposals/047-design-by-contract.md), and for loops and recursion [SEP-055: Static Verification](../../proposals/055-static-verification.md).
