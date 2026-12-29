---
sep: 090
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [numerical-computing]
depends-on: [087]
related: [059]
---

# Neighbors and Clusters

> **Status:** implemented. Answers #377. Uses `std.numbers.stats` (#371) for distances.

**Guide:** [`std.numbers.cluster`](../lang/std/numbers/cluster.md). **Example:** [`39-clusters.sl`](../examples/02-intermediate/39-clusters.sl).

## Motivation

"Which of these is most like that one?" and "which belong together?" are the first two questions
about data that has no labels. Both are short to write, and easy to write so that each run gives
something else.

## Proposal

```sigil
import std.numbers.cluster as cluster

fn main() -> None:
    let points = m![[0, 0], [1, 1], [9, 9]]

    for found in cluster.nearest(points, [0.4, 0.4], count=2):
        print(`row {found.row}, distance {found.distance}`)      # rows 0 and 1

    let groups = cluster.kmeans(points, 2)
    print(groups.labels)                                         # [0, 0, 1]
    print(groups.centers)
    print(groups.label([8.0, 8.5]))                              # 1
```

A row is one thing, and a column one property of it.

| Function | Result |
|---|---|
| `nearest(points, to, count=1, kind=Distance.Euclidean)` | `list[Neighbor]`, the nearest first; `kind` is a `Distance` of `std.numbers.stats` |
| `kmeans(points, count, seed=0, rounds=300)` | `Clusters` |

| `Clusters` | |
|---|---|
| `labels` | `list[int64]`: the group of each row, from 0 |
| `centers` | a matrix with a row for each group: the mean of its rows |
| `spread` | the sum of the squared distances to the centers: smaller is tighter |
| `finished` | whether the groups stopped changing before `rounds` was over |
| `label(point)` | the group of a new point |

### Rules

- **The same data and `seed` give the same groups**, on every run. Try some seeds, and keep the
  smallest `spread`.
- The numbers of the groups follow the order of their first row, so `labels` always starts with 0.
- Of two that are equally near, the lower row or group wins.
- A group that loses all its points gets the point that is farthest from its center. So there are
  always `count` groups.
- More groups or neighbors than there are rows, no rows, and points of another length end the
  program. So does a NaN: no distance to it means anything. The cosine of a row of zeros is one.
- `kmeans` also ends the program for an infinity, which has no mean.
- When `rounds` is over first, `centers` are still the means of `labels`, and a row can be nearer to
  another center.
- A `list[int64]` is an error of the compiler, as in [`std.numbers.stats`](087-statistics.md).
- `nearest` looks at each row. That is fast for 100,000 rows, and not for 100 million.

## Implementation notes

- In Sigil, on matrices, with k-means++ for the start and `random.seeded`. scikit-learn is the
  other side for `spread`, not for the numbers of the groups.
- `nearest` uses `stats.distances`. `kmeans` divides all points by a power of two and adds the
  squares itself, which is faster and gives the same order.

## Alternatives considered

- **Two modules, options in a record, and errors with an enum**, as in the issue. All the errors
  are mistakes in the call.

## Decisions

| Question | Decision |
|---|---|
| A fixed `seed`, or another start in each run? | fixed: a result that changes by itself looks like a bug |

## Not included

- An index for many points, groups by density (DBSCAN), and learning from labels.

## Revision history

### Update — 2026-12-28

- Linked neighbors and clusters to statistics and numeric matrices.
