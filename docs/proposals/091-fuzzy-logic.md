---
sep: 091
status: accepted
proposed: 2026-12-25
approved: 2026-12-25
implemented:
superseded-by:
---

# Fuzzy Logic

> **Status:** accepted. Answers #370.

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

fn main() -> None:
    let warm = fuzzy.rises(20, 30)
    let damp = fuzzy.triangle(40, 70, 100)
    print(warm.at(25))                                   # 0.5

    let fan = fuzzy.Controller(low=0, high=100)
    let slow = fuzzy.falls(0, 50)
    let fast = fuzzy.rises(50, 100)
    fan.rule(lambda heat, wet => fuzzy.both(warm.at(heat), damp.at(wet)), fast)
    fan.rule(lambda heat, wet => fuzzy.opposite(warm.at(heat)), slow)
    print(fan.decide(28, 65))
```

### Sets

| Function | Degree |
|---|---|
| `rises(start, end)`, `falls(start, end)` | from 0 to 1 between the two, or from 1 to 0 |
| `triangle(left, top, right)` | 1 at the top |
| `trapezoid(left, top_start, top_end, right)` | 1 between the two in the middle |
| `bell(center, width)` | a soft hill |

`set.at(value)` gives the degree, a `float64` from 0 to 1, or a matrix of them for a matrix.

### Combining

`both(a, b)` is the smaller one, `either(a, b)` the larger one, and `opposite(a)` is `1 - a`.

### Deciding

| `Controller(low, high, steps=200)` | |
|---|---|
| `rule(when, then)` | `when` is a function of the inputs that gives a degree, and `then` a set of the output |
| `decide(...inputs)` | `Option[float64]`: the center of all that the rules ask for, or `None` when none applies |

This is the method of Mamdani: each rule cuts its set at its degree, the largest one counts at
each place, and the center of the area is the answer.

- Points in the wrong order, and a degree outside of 0 to 1, end the program.
- `fuzzy.center(places, degrees)` is the last step alone.

## Implementation notes

- In Sigil, without anything new in the runtime, with its own tests. scikit-fuzzy is the other side.
- The number of inputs is fixed by the first rule. If a list of `float64` turns out simpler than
  any number of arguments, `when` and `decide` take a list.

## Alternatives considered

- **Rules as data**, `fuzzy.antecedent(0, warm)`. A lambda says the same with names in place of
  positions.
- **A type `Degree`.** It would have to be opened for each comparison and each print.

## Decisions

| Question | Decision |
|---|---|
| In the standard library, or a package? | a package, the first official one: few programs need it, and it needs nothing special |

## Not included

- The method of Sugeno, and fuzzy groups.
