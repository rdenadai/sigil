# `fuzzy`: Fuzzy Logic

**Status: implemented.**

"If it is warm, run the fan fast" has no exact number for warm. Fuzzy logic gives each value a
degree from 0 to 1, combines rules, and gets one number back.

`fuzzy` is a [package](../02-intermediate/10-packages.md), and not a part of the standard library.
It is in the folder [`packages/fuzzy`](../../../packages/fuzzy) of the Sigil repository. Add it to a
project from the repository, or by its path in a clone:

```sh
sigil add fuzzy --git https://git.rdenadai.dev/rdenadai/sigil.git --folder packages/fuzzy --rev main
sigil add fuzzy --path ../sigil/packages/fuzzy
```

```sigil
import fuzzy.logic as fuzzy

record Room:
    heat: float64
    wet: float64

fn main() -> None:
    let warm = fuzzy.rises(20, 30)
    let damp = fuzzy.triangle(40, 70, 100)

    let fan = fuzzy.Controller[Room](low=0, high=100)
    fan.rule(lambda room => fuzzy.both(warm.at(room.heat), damp.at(room.wet)), fuzzy.rises(50, 100))
    fan.rule(lambda room => fuzzy.opposite(warm.at(room.heat)), fuzzy.falls(0, 50))

    match fan.decide(Room { heat: 28, wet: 65 }):
        speed: float64 => print(speed.to_string(decimals=1))
        None => print('no rule applies')
```

This prints `66.4`.

## Curves

A `Curve` is a set with soft edges, such as "warm".

```text
fn rises(start: float64, end: float64) -> Curve
fn falls(start: float64, end: float64) -> Curve
fn triangle(left: float64, top: float64, right: float64) -> Curve
fn trapezoid(left: float64, top_start: float64, top_end: float64, right: float64) -> Curve
fn bell(center: float64, width: float64) -> Curve

fn at(self, value: float64) -> float64
fn over(self, values: Matrix[float64]) -> Matrix[float64]
```

- `rises` goes from 0 at `start` to 1 at `end`, and stays there. `falls` goes from 1 to 0.
- `triangle` is 1 only at `top`, and `trapezoid` from `top_start` to `top_end`. Both are 0 outside
  of `left` and `right`. Two equal points make a wall: `triangle(0, 0, 10)` starts with 1.
- `bell` is the curve of Gauss: `width` is its standard deviation, where the degree is 0.61.
- `curve.at(value)` is the degree of a number, and `curve.over(values)` a matrix of degrees.

## Combine degrees

```text
fn both(a: float64, b: float64) -> float64
fn either(a: float64, b: float64) -> float64
fn opposite(a: float64) -> float64
```

`both` is the smaller degree, `either` the larger one, and `opposite` is `1 - a`.

## Decide

```text
class Controller[T]:
    fn new(low: float64, high: float64, steps: int64 = 200) -> None
    fn rule(self, when: Callable[T, float64], then: Curve) -> None
    fn decide(self, now: T) -> Option[float64]

fn center(places: list[float64], degrees: list[float64]) -> Option[float64]
```

- `T` is what the rules look at: a record with a name for each input, or a `list[float64]`.
- `rule(when, then)` adds a rule: `when` gives the degree to which it applies, and `then` is what it
  asks for.
- `decide` follows the method of Mamdani. Each rule cuts its curve at its degree, the largest one
  counts at each place, and the center of the area is the answer.
- `decide` is `None` when no rule applies.
- `decide` looks at `steps + 1` places from `low` to `high`. More steps are slower and more exact.
- `center` is the last step alone: the center of the area below a line through the points.

## Mistakes in a call

Points in the wrong order, a point that is not finite, a value that is NaN, and a degree outside
of 0 to 1 end the program:

```text
contract violated: requires start < end
```

[Packages](../02-intermediate/10-packages.md) | [Guide](../README.md)

Designed in: [SEP-091: Fuzzy Logic](../../proposals/091-fuzzy-logic.md).
