# Static Verification

**Status: partial.** Works for functions over `bool`, `byte`, the integers, `Option`,
`Result`, and enums, without loops and recursion.

[Contracts](14-contracts.md) and [refinement types](15-refinement-types.md) are checked when
the program runs. With `--verify` the compiler also tries to prove them before that, for
every possible argument:

```sh
sigil check --verify main.sl
```

It needs the solver [z3](https://github.com/Z3Prover/z3) on your `PATH` (on Debian and
Ubuntu: `apt install z3`). Nothing else in Sigil needs it.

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
also those that are proven.

## What is verified

`--verify` looks at each function that is `pure`, has a contract, or calls a function that
has one. In it, these must hold wherever the program gets to them:

- `ensures`, `assert`, and the `requires` of a called function;
- the condition of a refinement type, as in `Port(number)`;
- a result of `+`, `-`, `*`, `-x`, and `abs` that fits its type, a divisor that is not 0, a
  shift count that fits, and a `byte(...)` from 0 to 255.

A function with a contract is known to its callers by that contract only. If a proof fails
because of that, make its `ensures` say more.

| Code | Meaning |
|---|---|
| `E0425` | not proven; the note has values that break it |
| `E0426` | the solver gave up at its limit |
| `E0427` | not verified: the function uses something outside the list below |
| `E0428` | clauses that contradict each other, such as `requires false`: everything follows from them, so nothing is proven |
| `E0429` | z3 is missing or failed; this one is an error |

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
another version may fail to prove the same thing.

A build saves the answers of z3 in its `build` folder, so code that did not change is not
proven again. `sigil check --verify` uses them, and gives up sooner than a build on
what is new.

## What it can follow

Types `bool`, `byte`, `int8`, `int32`, `int64`, refinements of them, and `Option`,
`Result`, and enums. Local variables, assignments, `if`, `match`, `return`, `assert`,
calls, `? :`, `??`, `is None`, `min`, `max`, `abs`, conversions, `print`, and all operators
except `**` and `/`. Everything else gives `E0427`: loops, recursion, floats, strings,
records, tuples, classes, methods, and generic functions.

An enum may still have a field of another type, such as a `string`. A function can test
which variant it has, and only the use of that field gives `E0427`. A counterexample shows
it as `...`:

```text
   = note: counterexample: shape = Shape.Named { name: ... }
```

Run [`32-static-verification.sl`](../../examples/04-expert/32-static-verification.sl) for a complete program.

[Previous: Workers](16-workers.md) | [Expert](README.md) | Next: [Compile-time values](18-comptime.md)

Designed in: [SEP-055: Static Verification](../../proposals/055-static-verification.md).
