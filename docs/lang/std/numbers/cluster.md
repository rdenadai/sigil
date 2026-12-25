# `std.numbers.cluster`: Neighbors and Groups

**Status: implemented.**

`std.numbers.cluster` answers two questions about data without labels: which of these is most like that
one, and which belong together?

```sigil
import std.numbers.cluster as cluster

fn main() -> None:
    let points = m![[0, 0], [1, 1], [9, 9]]

    for found in cluster.nearest(points, [0.4, 0.4], count=2):
        print(`row {found.row}, distance {found.distance.to_string(decimals=2)}`)

    let groups = cluster.kmeans(points, 2)
    print(groups.labels)
    print(groups.centers)
    print(groups.label([8.0, 8.5]))
```

This prints:

```text
row 0, distance 0.57
row 1, distance 0.85
[0, 0, 1]
[[0.5, 0.5],
 [9, 9]]
1
```

Run [`39-clusters.sl`](../../../examples/02-intermediate/39-clusters.sl) for a complete program.

A row of the matrix is one thing, and a column one property of it. A property with large numbers
counts more than one with small numbers. Bring them to the same size first when they should count
the same, for example `(points - points.mean(axis=0)) / points.std(axis=0)`.

## Neighbors

```text
fn nearest(points: AnyMatrix, to: Numbers, count: int64 = 1, kind: Distance = Distance.Euclidean) -> list[Neighbor]
```

`nearest` gives the `count` rows that are nearest to a point, the nearest first. A `Neighbor` is a
record with the `row` and its `distance`. [`Distance`](stats.md#distances) is the enum of
`std.numbers.stats`. The function looks at each row, which is fast for 100,000 of them.

`Numbers` is the name of the module for a `list[float64]` or a matrix of `float64`, `float32`, `int32`, or
`int8`, and `AnyMatrix` for one of these matrices.

## Groups

```text
fn kmeans(points: AnyMatrix, count: int64, seed: int64 = 0, rounds: int64 = 300) -> Clusters

class Clusters:
    labels: list[int64]
    centers: Matrix[float64]
    spread: float64
    finished: bool

    fn label(point: Numbers) -> int64
```

`kmeans` makes `count` groups whose rows are near their center, and gives them as a `Clusters`.

- `labels` has the group of each row. The numbers follow the first row of each group, so the first
  row is always in group 0.
- `centers` has a row for each group: the mean of its rows.
- `spread` is the sum of the squared distances of the rows to their centers. Smaller is tighter.
- `finished` is false when the groups still changed after `rounds` steps. Then a row can be nearer
  to the center of another group.
- `label` gives the group whose center is nearest to a new point.

The groups depend on the rows that the search starts from, which `seed` chooses. **The same points
and the same `seed` give the same groups**, on every run. With many groups, try some seeds and keep
the smallest `spread`:

```sigil
import std.numbers.cluster as cluster

fn grouped(points: Matrix[float64], count: int64) -> cluster.Clusters:
    let best = cluster.kmeans(points, count)
    for seed in 1..10:
        let next = cluster.kmeans(points, count, seed=seed)
        if next.spread < best.spread:
            best := next
    return best
```

## Rules

- Of two that are equally near, the lower row or group wins.
- No group is empty: one that loses all its rows gets the row that is farthest from its center.
- No rows, more neighbors or groups than rows, and a point of another length are mistakes in the
  program, and end it.
- So does a NaN, as no distance to it means anything. The cosine of a row of zeros is one.
  `kmeans` also ends the program for an infinity, which has no mean.
- A `list[int64]` is an error of the compiler, as in [`std.numbers.stats`](stats.md#which-numbers).

[Standard library](../README.md)

Designed in: [SEP-090: Neighbors and Clusters](../../../proposals/090-neighbors-and-clusters.md).
