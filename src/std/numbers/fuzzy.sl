module std.numbers.fuzzy

# Fuzzy logic: sets with soft edges, rules, and one number for all of them (SEP-091).

import std.numbers.math as math
import std.numbers.matrix as matrix
from std.numbers.math import is_finite

enum Shape:
    Slope { zero: float64, one: float64 }
    Trapezoid { left: float64, top_start: float64, top_end: float64, right: float64 }
    Bell { center: float64, width: float64 }

# A fuzzy set, as the curve that gives each value a degree from 0 to 1. The functions below make one.
export class Curve:
    shape: Shape

    fn new(shape: Shape):
        self.shape = shape

    pub fn at(self, value: float64) -> float64:
        requires value == value, 'NaN has no degree'
        return match self.shape:
            Slope { zero, one } => math.clamp((value - zero) / (one - zero), 0, 1)
            Bell { center, width } => math.exp(-0.5 * ((value - center) / width) ** 2.0)
            Trapezoid { left, top_start, top_end, right } => trapezoid_at(value, left, top_start, top_end, right)

    # The degree of each element, in a matrix with the same shape
    pub fn over(self, values: Matrix[float64]) -> Matrix[float64]:
        let flat = values.reshape([values.size()])
        let degrees: Matrix[float64] = matrix.zeros([values.size()])
        for index in 0..values.size():
            degrees.set([index], self.at(flat.get([index])))
        return degrees.reshape(values.shape())

fn trapezoid_at(value: float64, left: float64, top_start: float64, top_end: float64, right: float64) -> float64:
    if value < left or value > right:
        return 0.0
    if value < top_start:
        return (value - left) / (top_start - left)
    return value > top_end ? (right - value) / (right - top_end) : 1.0

# From 0 at `start` to 1 at `end`, and 1 after it
export fn rises(start: float64, end: float64) -> Curve:
    requires is_finite(start) and is_finite(end)
    requires start < end
    return Curve(Shape.Slope { zero: start, one: end })

# From 1 at `start` to 0 at `end`, and 1 before it
export fn falls(start: float64, end: float64) -> Curve:
    requires is_finite(start) and is_finite(end)
    requires start < end
    return Curve(Shape.Slope { zero: end, one: start })

export fn triangle(left: float64, top: float64, right: float64) -> Curve:
    requires is_finite(left) and is_finite(right)
    requires left <= top <= right
    requires left < right
    return trapezoid(left, top, top, right)

export fn trapezoid(left: float64, top_start: float64, top_end: float64, right: float64) -> Curve:
    requires is_finite(left) and is_finite(right)
    requires left <= top_start <= top_end <= right
    requires left < right
    return Curve(Shape.Trapezoid { left: left, top_start: top_start, top_end: top_end, right: right })

# The curve of Gauss: `width` is its standard deviation, where the degree is 0.61.
export fn bell(center: float64, width: float64) -> Curve:
    requires is_finite(center) and is_finite(width)
    requires width > 0
    return Curve(Shape.Bell { center: center, width: width })

fn is_degree(value: float64) -> bool:
    return 0 <= value <= 1

export fn both(a: float64, b: float64) -> float64:
    requires is_degree(a) and is_degree(b)
    return min(a, b)

export fn either(a: float64, b: float64) -> float64:
    requires is_degree(a) and is_degree(b)
    return max(a, b)

export fn opposite(a: float64) -> float64:
    requires is_degree(a)
    return 1.0 - a

# The center of the area below the line through these points, or None when it has no area
export fn center(places: list[float64], degrees: list[float64]) -> Option[float64]:
    requires places.len() == degrees.len()
    let area: float64 = 0.0
    let moment: float64 = 0.0
    for index in 0..places.len():
        assert is_degree(degrees.get(index))
        if index == 0:
            continue
        let start = places.get(index - 1)
        let width = places.get(index) - start
        assert width > 0
        let before = degrees.get(index - 1)
        let after = degrees.get(index)
        area += width * (before + after) / 2.0
        # Seen from `start`, so that no large place takes away the digits of a small area
        moment += width * (start * (before + after) / 2.0 + width * (before + 2.0 * after) / 6.0)
    return area > 0 ? moment / area : None

class Rule[T]:
    when: Callable[T, float64]
    then: Curve

    fn new(when: Callable[T, float64], then: Curve):
        self.when = when
        self.then = then

    fn degree(self, now: T) -> float64:
        let when = self.when
        let found = when(now)
        assert is_degree(found)
        return found

# The method of Mamdani. `T` is what a rule looks at, such as a record with the inputs.
export class Controller[T]:
    low: float64
    high: float64
    steps: int64
    rules: list[Rule[T]] = []

    fn new(low: float64, high: float64, steps: int64 = 200):
        requires is_finite(low) and is_finite(high)
        requires low < high
        requires steps > 0
        self.low = low
        self.high = high
        self.steps = steps

    pub fn rule(self, when: Callable[T, float64], then: Curve) -> None:
        self.rules.append(Rule(when, then))

    # Each rule cuts its curve at its degree, the largest one counts at each place, and the center of the area is the
    # answer. None when no rule applies.
    pub fn decide(self, now: T) -> Option[float64]:
        let places: list[float64] = []
        let degrees: list[float64] = []
        for step in 0..=self.steps:
            places.append(self.low + (self.high - self.low) * float64(step) / float64(self.steps))
            degrees.append(0.0)
        for rule in self.rules:
            let cut = rule.degree(now)
            if cut > 0:
                for index in 0..places.len():
                    let found = min(cut, rule.then.at(places.get(index)))
                    degrees.set(index, max(degrees.get(index), found))
        return center(places, degrees)
