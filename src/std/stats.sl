module std.stats

import std.math as math
import std.matrix as matrix

# How far two points are apart. `Hamming` counts the places that differ.
export enum Distance:
    Euclidean
    Manhattan
    Chebyshev
    Cosine
    Hamming

export record Summary:
    count: int64
    mean: float64
    deviation: float64
    min: float64
    q1: float64
    median: float64
    q3: float64
    max: float64

export fn mean(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> float64:
    requires size(values) > 0
    let sample = sample_of(vector(values))
    return sample.middle * sample.scale

export fn median(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> float64:
    requires size(values) > 0
    return vector(values).median()

# The value below which this part of the values lies. Between two values it is on the line from one to the other.
export fn quantile(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]], part: float64
) -> float64:
    requires size(values) > 0
    requires 0.0 <= part <= 1.0
    return vector(values).quantile(part)

# With `sample`, the values stand for many more, and the sum is divided by one less than their number.
export fn variance(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]], sample: bool = false
) -> float64:
    requires size(values) > 0
    requires not sample or size(values) > 1
    let found = sample_of(vector(values))
    return together(found, found, sample) * found.scale * found.scale

export fn deviation(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]], sample: bool = false
) -> float64:
    requires size(values) > 0
    requires not sample or size(values) > 1
    let found = sample_of(vector(values))
    return math.sqrt(together(found, found, sample)) * found.scale

export fn covariance(
    x: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    y: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    sample: bool = false
) -> float64:
    requires size(x) == size(y)
    requires size(x) > 0
    requires not sample or size(x) > 1
    let first = sample_of(vector(x))
    let second = sample_of(vector(y))
    return together(first, second, sample) * first.scale * second.scale

# From -1 to 1. NaN when one of the two never changes.
export fn correlation(
    x: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    y: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> float64:
    requires size(x) == size(y)
    requires size(x) > 0
    let first = sample_of(vector(x))
    let second = sample_of(vector(y))
    let spread = math.sqrt(together(first, first, false) * together(second, second, false))
    return math.clamp(together(first, second, false) / spread, -1.0, 1.0)

export fn describe(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Summary:
    requires size(values) > 0
    let numbers = vector(values)
    return Summary {
        count: numbers.size(),
        mean: mean(numbers),
        deviation: deviation(numbers),
        min: numbers.min(),
        q1: numbers.quantile(0.25),
        median: numbers.median(),
        q3: numbers.quantile(0.75),
        max: numbers.max()
    }

export fn distance(
    a: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    b: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    kind: Distance = Distance.Euclidean
) -> float64:
    requires size(a) == size(b)
    requires size(a) > 0
    return between(vector(a).expand_dims(0), 0, vector(b).expand_dims(0), 0, kind)

# Each row of `a` to each row of `b`: element [i, j] is the distance from row i to row j.
export fn distances(
    a: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    b: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    kind: Distance = Distance.Euclidean
) -> Matrix[float64]:
    requires columns(a) == columns(b)
    requires columns(a) > 0
    let first = numbers_of(a)
    let second = numbers_of(b)
    let height = first.shape().get(0)
    let width = second.shape().get(0)
    let found: Matrix[float64] = matrix.zeros([height, width])
    for i in 0..height:
        for j in 0..width:
            found.set([i, j], between(first, i, second, j, kind))
    return found

fn size(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    return match values:
        numbers: list[float64] => numbers.len()
        m: Matrix[float64] => m.size()
        m: Matrix[float32] => m.size()
        m: Matrix[int32] => m.size()
        m: Matrix[int8] => m.size()

# The length of a row, or -1 without rows and columns
fn columns(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    let shape = match m:
        m: Matrix[float64] => m.shape()
        m: Matrix[float32] => m.shape()
        m: Matrix[int32] => m.shape()
        m: Matrix[int8] => m.shape()
    return shape.len() == 2 ? shape.get(1) : -1

# In one dimension
fn vector(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> Matrix[float64]:
    let numbers = match values:
        numbers: list[float64] => made(matrix.from_list[float64](numbers))
        m: Matrix[float64] => m
        m: Matrix[float32] => numbers_of(m)
        m: Matrix[int32] => numbers_of(m)
        m: Matrix[int8] => numbers_of(m)
    return numbers.rank() == 1 ? numbers : numbers.reshape([numbers.size()])

fn numbers_of(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> Matrix[float64]:
    return match m:
        m: Matrix[float64] => m
        m: Matrix[float32] => made(m.convert[float64]())
        m: Matrix[int32] => made(m.convert[float64]())
        m: Matrix[int8] => made(m.convert[float64]())

# Each of these types fits in a float64, so there is always a matrix.
fn made(result: Result[Matrix[float64], matrix.MatrixError]) -> Matrix[float64]:
    return match result:
        Ok(m) => m
        Err(_) => m![]

# A sum that also adds what each step rounds away (Neumaier).
class Total:
    sum: float64 = 0.0
    lost: float64 = 0.0

    fn add(self, value: float64) -> None:
        let next = self.sum + value
        if abs(self.sum) >= abs(value):
            self.lost += (self.sum - next) + value
        else:
            self.lost += (value - next) + self.sum
        self.sum := next

    fn value(self) -> float64:
        # Without this, an infinite sum would be a NaN.
        return math.is_finite(self.sum) ? self.sum + self.lost : self.sum

# A power of two near the largest value. Numbers divided by it stay exact, and their squares are neither too large nor
# too small.
fn scale_of(largest: float64) -> float64:
    if largest == 0.0 or not math.is_finite(largest):
        return 1.0
    return math.pow(2.0, math.clamp(math.floor(math.log2(largest)), -1022.0, 1023.0))

# The values divided by a scale, and their mean
record Sample:
    values: Matrix[float64]
    scale: float64
    middle: float64

fn sample_of(values: Matrix[float64]) -> Sample:
    let least = values.min()
    let most = values.max()
    let scale = scale_of(abs(least) > abs(most) ? abs(least) : abs(most))
    let scaled = values / scale
    # The mean of equal values is that value, without a rounding.
    let middle = least == most ? least / scale : average(scaled)
    return Sample { values: scaled, scale: scale, middle: middle }

fn average(values: Matrix[float64]) -> float64:
    let total = Total()
    for index in 0..values.size():
        total.add(values.get([index]))
    return total.value() / float64(values.size())

# The mean of the products of the distances from the two means
fn together(x: Sample, y: Sample, sample: bool) -> float64:
    let products = Total()
    # What the rounded means are off by
    let left = Total()
    let right = Total()
    let count = x.values.size()
    for index in 0..count:
        let first = x.values.get([index]) - x.middle
        let second = y.values.get([index]) - y.middle
        products.add(first * second)
        left.add(first)
        right.add(second)
    let sum = products.value() - left.value() * right.value() / float64(count)
    return sum / float64(sample ? count - 1 : count)

# Row `i` of `a` to row `j` of `b`
fn between(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64, kind: Distance) -> float64:
    return match kind:
        Distance.Euclidean => euclidean(a, i, b, j)
        Distance.Manhattan => manhattan(a, i, b, j)
        Distance.Chebyshev => chebyshev(a, i, b, j)
        Distance.Cosine => cosine(a, i, b, j)
        Distance.Hamming => hamming(a, i, b, j)

fn euclidean(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64) -> float64:
    let largest = chebyshev(a, i, b, j)
    if largest == 0.0 or not math.is_finite(largest):
        return largest
    let scale = scale_of(largest)
    let total = Total()
    for column in 0..a.shape().get(1):
        let step = (a.get([i, column]) - b.get([j, column])) / scale
        total.add(step * step)
    return math.sqrt(total.value()) * scale

fn manhattan(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64) -> float64:
    let total = Total()
    for column in 0..a.shape().get(1):
        total.add(abs(a.get([i, column]) - b.get([j, column])))
    return total.value()

fn chebyshev(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64) -> float64:
    let largest: float64 = 0.0
    for column in 0..a.shape().get(1):
        let step = abs(a.get([i, column]) - b.get([j, column]))
        if step > largest or math.is_nan(step):
            largest := step
    return largest

fn cosine(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64) -> float64:
    let first = scale_of(largest_in(a, i))
    let second = scale_of(largest_in(b, j))
    let products = Total()
    let left = Total()
    let right = Total()
    for column in 0..a.shape().get(1):
        let x = a.get([i, column]) / first
        let y = b.get([j, column]) / second
        products.add(x * y)
        left.add(x * x)
        right.add(y * y)
    return 1.0 - math.clamp(products.value() / math.sqrt(left.value() * right.value()), -1.0, 1.0)

fn largest_in(m: Matrix[float64], row: int64) -> float64:
    let largest: float64 = 0.0
    for column in 0..m.shape().get(1):
        let value = abs(m.get([row, column]))
        largest := value > largest ? value : largest
    return largest

fn hamming(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64) -> float64:
    let count: float64 = 0.0
    for column in 0..a.shape().get(1):
        let step = a.get([i, column]) - b.get([j, column])
        if a.get([i, column]) != b.get([j, column]):
            # A NaN stays a NaN.
            count += math.is_nan(step) ? step : 1.0
    return count
