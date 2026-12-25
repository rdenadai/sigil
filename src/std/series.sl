module std.series

import std.matrix as matrix

# What happens beside the first and the last point
export enum Outside:
    Stop
    Nearest

# Which results come back: all, as many as values came in, or those where the whole kernel fits
export enum Overlap:
    Full
    Same
    Valid

# The value at `at` on the line between the two points beside it. `x` grows. The compiler gives a call the member of the
# result that belongs to `at`.
export fn interpolate(
    x: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    y: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    at: Union[float64, list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    outside: Outside = Outside.Stop
) -> Union[float64, list[float64], Matrix[float64]]:
    requires in_a_row(x) and in_a_row(y)
    requires size(x) == size(y)
    requires size(x) > 0
    requires grows(numbers(x))
    requires outside == Outside.Nearest or inside(numbers(x), at)
    let xs = numbers(x)
    let ys = numbers(y)
    return match at:
        place: float64 => value_at(xs, ys, place)
        places: list[float64] => values_at(xs, ys, places)
        places: Matrix[float64] => matrix_of(values_at(xs, ys, numbers(places)))
        places: Matrix[float32] => matrix_of(values_at(xs, ys, numbers(places)))
        places: Matrix[int32] => matrix_of(values_at(xs, ys, numbers(places)))
        places: Matrix[int8] => matrix_of(values_at(xs, ys, numbers(places)))

# The area below the lines between the points. Without `x`, the points are `step` apart.
export fn integrate(
    y: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    x: Option[Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]] = None,
    step: float64 = 1.0
) -> float64:
    requires in_a_row(y)
    requires step > 0.0
    requires x is None or step == 1.0
    requires x is None or in_a_row(places_of(x)) and size(places_of(x)) == size(y)
    requires grows(numbers(places_of(x)))
    let heights = numbers(y)
    let places = numbers(places_of(x))
    let total: float64 = 0.0
    for index in 0..heights.len():
        if index > 0:
            let width = x is None ? step : places.get(index) - places.get(index - 1)
            total += width * (heights.get(index - 1) / 2.0 + heights.get(index) / 2.0)
    return total

# Each value less the one before it, so there is one less
export fn differences(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Union[list[float64], Matrix[float64]]:
    requires in_a_row(values)
    let all_values = numbers(values)
    let found: list[float64] = []
    for index in 0..all_values.len():
        if index > 0:
            found.append(all_values.get(index) - all_values.get(index - 1))
    return as_given(found, values)

# The average of each window that is full: `size - window + 1` results
export fn moving_average(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]], window: int64
) -> Union[list[float64], Matrix[float64]]:
    requires in_a_row(values)
    requires 1 <= window <= size(values)
    return as_given(averages(numbers(values), window), values)

# Each value spread by the kernel. Outside the values are zeros.
export fn convolve(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    kernel: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    overlap: Overlap = Overlap.Full
) -> Union[list[float64], Matrix[float64]]:
    requires in_a_row(values) and in_a_row(kernel)
    requires size(values) > 0 and size(kernel) > 0
    requires overlap != Overlap.Valid or size(kernel) <= size(values)
    return as_given(spread(numbers(values), numbers(kernel), overlap), values)

# How well the pattern fits at each place. The first result with `Full` is for the pattern `size - 1` places before the
# start.
export fn correlate(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    pattern: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    overlap: Overlap = Overlap.Full
) -> Union[list[float64], Matrix[float64]]:
    requires in_a_row(values) and in_a_row(pattern)
    requires size(values) > 0 and size(pattern) > 0
    requires overlap != Overlap.Valid or size(pattern) <= size(values)
    return as_given(spread(numbers(values), backwards(numbers(pattern)), overlap), values)

fn places_of(
    x: Option[Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]]
) -> Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]:
    return match x:
        None => m![]
        places: list[float64] => places
        places: Matrix[float64] => places
        places: Matrix[float32] => places
        places: Matrix[int32] => places
        places: Matrix[int8] => places

fn size(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    return match values:
        items: list[float64] => items.len()
        m: Matrix[float64] => m.size()
        m: Matrix[float32] => m.size()
        m: Matrix[int32] => m.size()
        m: Matrix[int8] => m.size()

fn in_a_row(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> bool:
    return match values:
        _: list[float64] => true
        m: Matrix[float64] => m.rank() == 1
        m: Matrix[float32] => m.rank() == 1
        m: Matrix[int32] => m.rank() == 1
        m: Matrix[int8] => m.rank() == 1

fn numbers(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> list[float64]:
    return match values:
        items: list[float64] => items
        m: Matrix[float64] => listed(m.to_flat_list())
        m: Matrix[float32] => converted(m.convert[float64]())
        m: Matrix[int32] => converted(m.convert[float64]())
        m: Matrix[int8] => converted(m.convert[float64]())

# Each of these types fits in a float64, so there is always a matrix.
fn converted(result: Result[Matrix[float64], matrix.MatrixError]) -> list[float64]:
    return match result:
        Ok(m) => listed(m.to_flat_list())
        Err(_) => []

fn listed(result: Result[list[float64], matrix.MatrixError]) -> list[float64]:
    return match result:
        Ok(items) => items
        Err(_) => []

fn matrix_of(found: list[float64]) -> Matrix[float64]:
    return match matrix.from_list[float64](found):
        Ok(m) => m
        Err(_) => m![]

fn as_given(
    found: list[float64], values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Union[list[float64], Matrix[float64]]:
    return match values:
        _: list[float64] => found
        _ => matrix_of(found)

fn grows(x: list[float64]) -> bool:
    for index in 0..x.len():
        if index > 0 and not (x.get(index - 1) < x.get(index)):
            return false
    return true

# A NaN is not beside the points: its result is a NaN.
fn inside(
    x: list[float64], at: Union[float64, list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> bool:
    let places = match at:
        place: float64 => [place]
        places: list[float64] => places
        m: Matrix[float64] => numbers(m)
        m: Matrix[float32] => numbers(m)
        m: Matrix[int32] => numbers(m)
        m: Matrix[int8] => numbers(m)
    for place in places:
        if place < x.get(0) or place > x.get(x.len() - 1):
            return false
    return true

fn values_at(x: list[float64], y: list[float64], places: list[float64]) -> list[float64]:
    let found: list[float64] = []
    for place in places:
        found.append(value_at(x, y, place))
    return found

fn value_at(x: list[float64], y: list[float64], place: float64) -> float64:
    if place != place:
        return place
    # The last point that is not after the place
    let low: int64 = 0
    let high = x.len()
    loop high - low > 1:
        let middle = (low + high) // 2
        if x.get(middle) <= place:
            low := middle
        else:
            high := middle
    # Also for a place beside the points: there it is the nearest one.
    if place <= x.get(low) or high == x.len():
        return y.get(low)
    let width = x.get(high) - x.get(low)
    let rise = y.get(high) - y.get(low)
    let before = (place - x.get(low)) / width
    # From the nearer point, so the result is never beyond the other one.
    if before <= 0.5:
        return y.get(low) + rise * before
    return y.get(high) - rise * ((x.get(high) - place) / width)

# Each window ends in a block of its own length, and the rest of it is the end of the block before. With the sums from the
# start and to the end of each block, a window is one addition, and a NaN stays in the windows that hold it.
fn averages(values: list[float64], window: int64) -> list[float64]:
    let to_end = [...values]
    for back in 1..=values.len():
        let index = values.len() - back
        if back > 1 and (index + 1) % window != 0:
            to_end.set(index, to_end.get(index) + to_end.get(index + 1))
    let found: list[float64] = []
    let from_start: float64 = 0.0
    for index in 0..values.len():
        let value = values.get(index)
        from_start := index % window == 0 ? value : from_start + value
        let first = index - window + 1
        if first >= 0:
            let sum = first % window == 0 ? from_start : to_end.get(first) + from_start
            found.append(sum / float64(window))
    return found

fn spread(values: list[float64], kernel: list[float64], overlap: Overlap) -> list[float64]:
    let count = values.len()
    let reach = kernel.len()
    let first = match overlap:
        Overlap.Full => 0
        Overlap.Same => (reach - 1) // 2
        Overlap.Valid => reach - 1
    let results = match overlap:
        Overlap.Full => count + reach - 1
        Overlap.Same => count
        Overlap.Valid => count - reach + 1
    let found: list[float64] = []
    for place in first..(first + results):
        let sum: float64 = 0.0
        let start = place < reach ? 0 : place - reach + 1
        let stop = place < count ? place + 1 : count
        for index in start..stop:
            sum += values.get(index) * kernel.get(place - index)
        found.append(sum)
    return found

fn backwards(values: list[float64]) -> list[float64]:
    let found: list[float64] = []
    for back in 1..=values.len():
        found.append(values.get(values.len() - back))
    return found
