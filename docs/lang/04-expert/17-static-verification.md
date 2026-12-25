# Static Verification

**Status: implemented.** It follows only [part of the language](#what-it-can-follow).

[Contracts](14-contracts.md) and [refinement types](15-refinement-types.md) are checked when
the program runs. With `--verify` the compiler also tries to prove them before that, for
every possible argument:

```sh
sigil check --verify main.sl
```

It needs the solver [z3](https://github.com/Z3Prover/z3) on your `PATH` (on Debian and
Ubuntu: `apt install z3`). Nothing else in Sigil needs it. Sigil is tested with z3 4.8.12,
which Debian and Ubuntu have, and with 5.5. Another version can prove a little more or less.

## A proof

```sigil
pure fn middle(low: int32, high: int32) -> int32:
    requires 0 <= low <= high
    ensures low <= result <= high
    return low + (high - low) // 2
```

```text
verified 1 function(s), 0 not proven, 0 not verified
```

No arguments that `requires` allows can break `ensures`, make a number too large for
`int32`, or stop the program in another way.

## A counterexample

The usual way to write it is wrong for large numbers:

```sigil
    return (low + high) // 2
```

```text
warning[E0425]: cannot prove that this sum fits int32
  --> main.sl:4:17
   |
 4 |     return (low + high) // 2
   |                 ^
   = note: counterexample: low = 2147483647, high = 2147483647
```

This is a warning. The program still compiles, and it still has all its runtime checks,
also those that are proven, unless you [remove them](#remove-proven-checks).

## What is verified

`--verify` looks at each function that is `pure`, has a contract, or calls a function that
has one. In it, these must hold wherever the program gets to them:

- `ensures`, `assert`, and the `requires` of a called function;
- the condition of a refinement type, as in `Port(number)`;
- a result of `+`, `-`, `*`, `-x`, and `abs` that fits its type, a divisor that is not 0, a
  shift count that fits, and a `byte(...)` from 0 to 255.

A function with a contract is known to its callers by that contract only. If a proof fails
because of that, make its `ensures` say more. A clause, an invariant, or a [lemma](#lemmas) that
calls a pure function also knows one step of its body.

| Code | Meaning |
|---|---|
| `E0425` | not proven; the note has values that break it |
| `E0426` | the solver gave up at its limit |
| `E0427` | not verified: the function uses something outside the list below |
| `E0428` | clauses that contradict each other, such as `requires false`: everything follows from them, so nothing is proven |
| `E0429` | z3 is missing or failed; this one is an error |

## Loops

The solver knows nothing of the earlier iterations of a loop, except what an
[`invariant`](14-contracts.md#loops) says. It proves that the invariant holds before the
loop, and that an iteration keeps it. After the loop it knows the invariant, and that the
test is false:

```sigil
pure fn sum_to(n: int32) -> int64:
    requires n >= 0
    ensures result == int64(n) * (int64(n) + 1) // 2
    let total: int64 = 0
    let i = 0
    loop i < n:
        invariant 0 <= i <= n
        invariant total == int64(i) * (int64(i) + 1) // 2
        decreases n - i
        i += 1
        total += int64(i)
    return total
```

Without the first `invariant`, `i` could be anything after the loop, and `ensures` fails:

```text
warning[E0425]: cannot prove that `ensures result == int64(n) * (int64(n) + 1) // 2` holds
   = note: counterexample: n = 2147483643; in the loop i = 2147483644, total = 2305843001697501190;
     it is from a state after a loop, which may never occur; a stronger invariant can exclude it
```

Such a counterexample can start in the middle of the loop, with values that the program
never has. The loop is right then, but the invariant says too little.

`decreases` proves that the loop ends. Without it the rest still counts, but only if the
loop ends, and the summary says so: `verified 1 function(s) (1 only if they end)`. So
does that of a function that calls it, or that compares or prints objects, whose methods
can loop. A `for` over a range always ends.

## Recursion

A function that calls itself is known in that call by its contract only, as any other
function. A [`decreases`](14-contracts.md#recursion) proves that the recursion ends:

```sigil
pure fn sum(n: int32) -> int64:
    requires n >= 0
    ensures result == int64(n) * (int64(n) + 1) // 2
    decreases n
    return n == 0 ? 0 : int64(n) + sum(n - 1)
```

Without it, or with a value that does not get smaller, the proof counts only if the
function ends. The summary says so, and no clause can call the function.

## Lemmas

Some facts are true, but the solver cannot find the proof alone, because it takes an
induction. A lemma is that proof:

```sigil
pure fn total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures 0 <= result <= int64(n) * 1000
    decreases n
    return n == 0 ? 0 : int64(n) + total(n - 1)

lemma fn closed_form(n: int32) -> None:
    requires 0 <= n <= 1000
    ensures total(n) * 2 == int64(n) * int64(n + 1)
    decreases n
    if n > 0:
        closed_form(n - 1)
```

Its body shows why `ensures` is true. For 0 there is nothing to say. For every other `n` the
call says that it is true for `n - 1`, and the solver does the step from there to `n`.

Call the lemma where you need the fact, for the values that you need:

```sigil
pure fn quick_total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures result == total(n)
    closed_form(n)
    return int64(n) * int64(n + 1) // 2
```

A lemma has no code in the program, and nothing computes the arguments of its calls. It returns
`None`, needs an `ensures`, and stands at the top of a file. A call is a statement of its own
(otherwise `E0436`).

A lemma without a complete proof says nothing to its callers, as if the call was not there:

```sigil
lemma fn positive(n: int32) -> None:
    ensures n > 0
    positive(n)
```

```text
warning[E0425]: the calls of the lemma 'positive' give no fact: it may not end
   = help: A proof by induction needs a `decreases`
```

A lemma also needs a proof of each function that it uses.

## Code that needs a proof

`@verify(strict)` before a function makes each of these an error, so the program does not
compile without a proof:

```sigil
@verify(strict)
pure fn middle(low: int32, high: int32) -> int32:
    requires 0 <= low <= high
    ensures low <= result <= high
    return low + (high - low) // 2
```

A build or a run verifies strict functions also without `--verify`, so it needs z3.
`sigil check` and your editor do so only with `--verify`. `sigil test` never needs a proof: there
`--verify` looks for arguments that make [property tests](../02-intermediate/09-testing.md#property-tests) fail.

For a whole project, use `sigil.toml`:

```toml
[verify]
mode = "strict"
solver = "z3 4.13"
```

Both lines are optional. `mode` makes every function of your project strict, but not
those of its dependencies. `solver` makes strict code refuse other versions of z3, because
another version may fail to prove the same thing. `solver = "cvc5"` uses the solver
[cvc5](https://cvc5.github.io) instead, also with `sigil test --verify`. The compiler is
tested with z3 only.

A build saves the answers of z3 in its `build` folder, so code that did not change is not
proven again. `sigil check --verify` uses them, and gives up sooner than a build on
what is new.

## Remove proven checks

A program checks its contracts, and stops when a `+`, `//`, or `<<` on integers would give a
wrong result. A build can leave out the checks that the solver proves:

```sh
sigil build --verify=remove --optimize main.sl
```

```text
verified 7 function(s), 0 not proven, 0 not verified; removed 37 check(s)
```

A check that is not proven stays, and no proof may rest on it:

```sigil
pure fn share(people: int32) -> int32:
    assert people > 0      # not proven, so it stays
    return 100 // people   # stays too; with `requires people > 0` it is removed
```

`requires` goes call by call. The function keeps its check for every other caller, such as
code that is not verified, or C:

```sigil
pure fn half(n: int32) -> int32:
    requires n >= 0
    ensures result >= 0
    return n // 2

pure fn quarter(n: int32) -> int32:
    requires n >= 0
    return half(half(n))   # both calls are proven, and run without the check of `half`

fn main() -> None:
    let n = int32(input())
    print(quarter(n))      # stops for -1, as before
```

A function keeps all its clauses when nothing proves that it ends, or when they contradict
each other. A clause also stays when it calls a function that has no complete proof.
The full rules are in
[SEP-055](../../proposals/055-static-verification.md#removal-of-proven-checks).

The solver runs again for each such build, and does not use its saved answers.

## Records and lists

The `invariant` of a record is something to prove where you build one, and a fact everywhere
else. For a list the solver knows its length, the type of its elements, and the elements that
your function reads. An index that is not in the list stops the program, so each `get` needs a
proof:

```sigil
pure fn find(items: list[int32], wanted: int32) -> int64:
    ensures result == -1 or items.get(result) == wanted
    for index, item in items:
        if item == wanted:
            return index
    return -1

pure fn last(items: list[int32]) -> int32:
    return items.get(items.len() - 1)
```

```text
warning[E0425]: cannot prove that this index is inside of the sequence
   = note: counterexample: items = []
```

A function can use `append` and `set` on a list that it makes itself, also through a second name.
It cannot change a list that other code may hold, such as a parameter, or one that it gave to
another function (`E0427`). After a call of a function that is not `pure`, nothing is known of a
list that the call could reach, except what its `ensures` says.

Use `clone()` to keep a list for yourself.

## Strings

Of a string the solver knows `len`, and whether it is equal to another one. It knows a literal
completely:

```sigil
type Name = string where 0 < value.len() <= 20

pure fn share(name: Name, points: int64) -> int64:
    return points // name.len()

pure fn code(answer: string) -> int32:
    ensures (answer == 'yes') == (result == 1)
    return answer == 'yes' ? 1 : 0
```

It knows nothing of the text of a template like `` `{x}` ``. Other methods, such as `trim`, the order of
strings, and a `for` over the characters give `E0427`.

## What it can follow

Types `bool`, `byte`, `int8`, `int32`, `int64`, refinements of them, `Option`,
`Result`, enums, records, tuples, lists, arrays, and strings. Local variables, assignments, `if`, `match`, `return`, `assert`,
`loop`, `for` over a range like `0..n`, a list or an array, calls, `? :`, `??`, `is None`, `in` a list or a range like `0..n`, `min`, `max`, `abs`, conversions, `print`, and all operators
except `**` and `/`. Everything else gives `E0427`: a `for` over something else, floats,
maps, sets, classes, methods, and generic functions.

An enum may still have a field of another type, such as a `float64`. A function can test
which variant it has, and only the use of that field gives `E0427`. A counterexample shows
it as `...`:

```text
   = note: counterexample: shape = Shape.Named { name: ... }
```

Run [`32-static-verification.sl`](../../examples/04-expert/32-static-verification.sl),
[`32a-verified-lists.sl`](../../examples/04-expert/32a-verified-lists.sl),
[`32b-verified-strings.sl`](../../examples/04-expert/32b-verified-strings.sl), and
[`32c-lemmas.sl`](../../examples/04-expert/32c-lemmas.sl) for complete programs.

[Previous: Workers](16-workers.md) | [Expert](README.md) | Next: [Compile-time values](18-comptime.md)

Designed in: [SEP-055: Static Verification](../../proposals/055-static-verification.md).
