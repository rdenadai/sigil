module std.cluster

import std.math as math
import std.matrix as matrix
import std.random as random
import std.stats as stats
from std.stats import Distance

# A row of the points, and how far away it is
export record Neighbor:
    row: int64
    distance: float64

# Groups of rows. Their numbers follow the order of their first row, so the first row is always in group 0.
export class Clusters:
    # The group of each row
    pub labels: list[int64]
    # A row for each group: the mean of its rows
    pub centers: Matrix[float64]
    # The sum of the squared distances to the centers
    pub spread: float64
    # Whether the groups stopped changing before `rounds` was over
    pub finished: bool

    fn new(labels: list[int64], centers: Matrix[float64], spread: float64, finished: bool):
        self.labels = labels
        self.centers = centers
        self.spread = spread
        self.finished = finished

    # The group whose center is nearest to a new point
    pub fn label(
        self, point: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
    ) -> int64:
        requires size(point) == columns(self.centers)
        let place = row_of(point)
        check_finite(place)
        # The same steps as in `kmeans`, so a row gets the group that it has there.
        let scale = scale_of(max(largest_in(place), largest_in(self.centers)))
        return nearest_center(place / scale, 0, self.centers / scale).row

# The nearest rows, the nearest first. Of two that are equally near, the lower row comes first.
export fn nearest(
    points: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    to: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    count: int64 = 1,
    kind: Distance = Distance.Euclidean
) -> list[Neighbor]:
    requires columns(points) > 0
    requires size(to) == columns(points)
    requires 1 <= count <= rows(points)
    let found = stats.distances(points, row_of(to), kind).reshape([rows(points)])
    # A NaN in the points, or the direction of a row of zeros
    assert not math.is_nan(found.max())
    let order = found.argsort(axis=0)
    let neighbors: list[Neighbor] = []
    for place in 0..count:
        let row = order.get([place])
        neighbors.append(Neighbor { row: row, distance: found.get([row]) })
    return neighbors

# Groups whose rows are near their center. The same `seed` gives the same groups.
export fn kmeans(
    points: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]],
    count: int64,
    seed: int64 = 0,
    rounds: int64 = 300
) -> Clusters:
    requires columns(points) > 0
    requires 1 <= count <= rows(points)
    requires rounds >= 1
    let whole = numbers_of(points)
    check_finite(whole)
    let scale = scale_of(largest_in(whole))
    let data = whole / scale
    let centers = first_centers(data, count, random.seeded(seed))
    let labels: list[int64] = []
    let finished = false
    for _ in 0..rounds:
        let next = grouped(data, centers)
        if next == labels:
            finished := true
            break
        labels := next
        centers := means(data, labels, count)
    let spread: float64 = 0.0
    for row in 0..labels.len():
        spread += squared(data, row, centers, labels.get(row))
    return Clusters(labels, centers * scale, spread * scale * scale, finished)

# k-means++: each next center is a row, and more likely one that is far from the centers so far.
fn first_centers(data: Matrix[float64], count: int64, rng: random.Rng) -> Matrix[float64]:
    let height = data.shape().get(0)
    let centers: Matrix[float64] = matrix.zeros([count, data.shape().get(1)])
    copy_row(data, rng.int_between(0, height - 1), centers, 0)
    let far: list[float64] = []
    for row in 0..height:
        far.append(squared(data, row, centers, 0))
    for group in 1..count:
        copy_row(data, chosen(far, rng.float()), centers, group)
        for row in 0..height:
            far.set(row, min(far.get(row), squared(data, row, centers, group)))
    return centers

# The place where the sum of the weights passes this part of all of them. 0 when every weight is 0.
fn chosen(weights: list[float64], part: float64) -> int64:
    let total: float64 = 0.0
    for weight in weights:
        total += weight
    let sum: float64 = 0.0
    let last: int64 = 0
    for place in 0..weights.len():
        if weights.get(place) > 0.0:
            sum += weights.get(place)
            last := place
            if sum > part * total:
                break
    return last

# The nearest center of each row. No group stays empty, and the numbers follow the first row of each group.
fn grouped(data: Matrix[float64], centers: Matrix[float64]) -> list[int64]:
    let labels: list[int64] = []
    let far: list[float64] = []
    let sizes: list[int64] = []
    for _ in 0..centers.shape().get(0):
        sizes.append(0)
    for row in 0..data.shape().get(0):
        let found = nearest_center(data, row, centers)
        labels.append(found.row)
        far.append(found.distance)
        sizes.set(found.row, sizes.get(found.row) + 1)
    for group in 0..sizes.len():
        if sizes.get(group) == 0:
            let row = farthest(far, labels, sizes)
            sizes.set(labels.get(row), sizes.get(labels.get(row)) - 1)
            sizes.set(group, 1)
            labels.set(row, group)
            far.set(row, 0.0)
    return in_order(labels, sizes.len())

# The first of the rows that are farthest from their center, and not alone in their group
fn farthest(far: list[float64], labels: list[int64], sizes: list[int64]) -> int64:
    let found: int64 = -1
    for row in 0..far.len():
        if sizes.get(labels.get(row)) > 1 and (found < 0 or far.get(row) > far.get(found)):
            found := row
    return found

fn in_order(labels: list[int64], count: int64) -> list[int64]:
    let numbers: list[int64] = []
    for _ in 0..count:
        numbers.append(-1)
    let next: int64 = 0
    let found: list[int64] = []
    for label in labels:
        if numbers.get(label) < 0:
            numbers.set(label, next)
            next += 1
        found.append(numbers.get(label))
    return found

# The mean of the rows of each group. It is measured from the first of them, so rows that are equal have exactly
# themselves as the center, and rows far from zero lose no digits.
fn means(data: Matrix[float64], labels: list[int64], count: int64) -> Matrix[float64]:
    let width = data.shape().get(1)
    let sums: Matrix[float64] = matrix.zeros([count, width])
    let firsts: list[int64] = []
    let sizes: list[int64] = []
    for row in 0..labels.len():
        let group = labels.get(row)
        if group == firsts.len():
            firsts.append(row)
            sizes.append(0)
        sizes.set(group, sizes.get(group) + 1)
        let first = firsts.get(group)
        for column in 0..width:
            let step = data.get([row, column]) - data.get([first, column])
            sums.set([group, column], sums.get([group, column]) + step)
    for group in 0..count:
        for column in 0..width:
            let step = sums.get([group, column]) / float64(sizes.get(group))
            sums.set([group, column], data.get([firsts.get(group), column]) + step)
    return sums

# `row` is the number of the center, and the distance is squared. Of two equally near, the lower one.
fn nearest_center(data: Matrix[float64], row: int64, centers: Matrix[float64]) -> Neighbor:
    let best: int64 = 0
    let least = squared(data, row, centers, 0)
    for group in 1..centers.shape().get(0):
        let found = squared(data, row, centers, group)
        if found < least:
            least := found
            best := group
    return Neighbor { row: best, distance: least }

fn squared(a: Matrix[float64], i: int64, b: Matrix[float64], j: int64) -> float64:
    let total: float64 = 0.0
    for column in 0..a.shape().get(1):
        let step = a.get([i, column]) - b.get([j, column])
        total += step * step
    return total

fn copy_row(source: Matrix[float64], i: int64, into: Matrix[float64], j: int64) -> None:
    for column in 0..source.shape().get(1):
        into.set([j, column], source.get([i, column]))

fn largest_in(m: Matrix[float64]) -> float64:
    return max(abs(m.min()), abs(m.max()))

# A power of two near the largest value. A division by it is exact, and then the squares fit in a float64.
fn scale_of(largest: float64) -> float64:
    if largest == 0.0:
        return 1.0
    return math.pow(2.0, math.clamp(math.floor(math.log2(largest)), -1022.0, 1023.0))

fn check_finite(m: Matrix[float64]) -> None:
    assert math.is_finite(m.min()) and math.is_finite(m.max())

fn size(values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    return match values:
        numbers: list[float64] => numbers.len()
        m: Matrix[float64] => m.size()
        m: Matrix[float32] => m.size()
        m: Matrix[int32] => m.size()
        m: Matrix[int8] => m.size()

fn shape_of(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> list[int64]:
    return match m:
        m: Matrix[float64] => m.shape()
        m: Matrix[float32] => m.shape()
        m: Matrix[int32] => m.shape()
        m: Matrix[int8] => m.shape()

fn rows(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    return shape_of(m).get(0)

# -1 without two dimensions
fn columns(m: Union[Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]) -> int64:
    let shape = shape_of(m)
    return shape.len() == 2 ? shape.get(1) : -1

# A matrix with one row
fn row_of(
    values: Union[list[float64], Matrix[float64], Matrix[float32], Matrix[int32], Matrix[int8]]
) -> Matrix[float64]:
    let numbers = match values:
        numbers: list[float64] => made(matrix.from_list[float64](numbers))
        m: Matrix[float64] => m
        m: Matrix[float32] => numbers_of(m)
        m: Matrix[int32] => numbers_of(m)
        m: Matrix[int8] => numbers_of(m)
    return numbers.reshape([1, numbers.size()])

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
