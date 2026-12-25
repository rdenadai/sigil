---
sep: 091
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
---

# Fuzzy Logic

> **Status:** implemented. Answers #370.

**Guide:** [Fuzzy logic](../lang/packages/fuzzy.md). **Example:** [`36-fuzzy/`](../examples/02-intermediate/36-fuzzy/main.sl).

## Motivation

"If it is warm, run the fan fast" has no exact number for warm. Fuzzy logic gives each value a
degree from 0 to 1, combines rules, and gets one number back. Small controllers use it, and it is
a good example of what a library in Sigil can look like.

Few programs need it, and it needs nothing special from the compiler. So it is a package
([SEP-039](039-package-manager.md)) in the folder `packages/fuzzy` of this repository, the first
official one, and not a part of the standard library.

## Proposal

```sigil
import fuzzy.logic as fuzzy

record Room:
    heat: float64
    wet: float64

fn main() -> None:
    let warm = fuzzy.rises(20, 30)
    let damp = fuzzy.triangle(40, 70, 100)
    print(warm.at(25))                                   # 0.5

    let fan = fuzzy.Controller[Room](low=0, high=100)
    let slow = fuzzy.falls(0, 50)
    let fast = fuzzy.rises(50, 100)
    fan.rule(lambda room => fuzzy.both(warm.at(room.heat), damp.at(room.wet)), fast)
    fan.rule(lambda room => fuzzy.opposite(warm.at(room.heat)), slow)
    print(fan.decide(Room { heat: 28, wet: 65 }))        # about 66.4
```

### Sets

| Function | Degree |
|---|---|
| `rises(start, end)`, `falls(start, end)` | from 0 to 1 between the two, or from 1 to 0 |
| `triangle(left, top, right)` | 1 at the top |
| `trapezoid(left, top_start, top_end, right)` | 1 between the two in the middle |
| `bell(center, width)` | a soft hill |

Each gives a `Curve`. `curve.at(value)` is the degree, a `float64` from 0 to 1, and
`curve.over(matrix)` a matrix of them.

### Combining

`both(a, b)` is the smaller one, `either(a, b)` the larger one, and `opposite(a)` is `1 - a`.

### Deciding

| `Controller[T](low, high, steps=200)` | |
|---|---|
| `rule(when, then)` | `when` is a function that takes a `T` and gives a degree, and `then` a `Curve` of the output |
| `decide(now)` | `Option[float64]`: the center of all that the rules ask for, or `None` when none applies |

This is the method of Mamdani: each rule cuts its set at its degree, the largest one counts at
each place, and the center of the area is the answer.

- `T` is what the rules look at: a record with a name for each input, or a `list[float64]`.
- Points in the wrong order, and a degree outside of 0 to 1, end the program.
- `fuzzy.center(places, degrees)` is the last step alone.

## Implementation notes

- In Sigil, without anything new in the runtime, with its own tests. scikit-fuzzy is the other side.
- A program names the package by its path. `sigil publish` and git dependencies need a package at
  the top of its repository ([SEP-039](039-package-manager.md#workspaces)), so this one is not in an index.

## Alternatives considered

- **Rules as data**, `fuzzy.antecedent(0, warm)`. A lambda says the same with names in place of
  positions.
- **A type `Degree`.** It would have to be opened for each comparison and each print.

- **A function with any number of inputs**, `decide(28, 65)`. Sigil has no such functions, and a
  record gives the inputs names at both ends.
- **One `at` for a number and for a matrix.** A function has one type of result, so the matrix has
  its own name, `over`.

## Decisions

| Question | Decision |
|---|---|
| What is the type of a set called? | `Curve`: `Set` is close to the builtin `set`, and the compiler refuses it |
| In the standard library, or a package? | a package, the first official one: few programs need it, and it needs nothing special |

## Not included

- The method of Sugeno, and fuzzy groups.
