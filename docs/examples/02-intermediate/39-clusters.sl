# Which rows are most like this one, and which belong together

import std.numbers.cluster as cluster
from std.numbers.stats import Distance

fn main() -> None:
    # The weight in kilograms, and the length in centimeters
    let animals = m![[4.0, 46.0], [5.0, 50.0], [30.0, 100.0], [3.5, 44.0], [34.0, 110.0]]

    for found in cluster.nearest(animals, [4.2, 46.5], count=2):
        print(`row {found.row}, distance {found.distance.to_string(decimals=2)}`)
    let straight = cluster.nearest(animals, [4.2, 46.5], count=2, kind=Distance.Manhattan)
    print(straight.get(1).row)

    let groups = cluster.kmeans(animals, 2)
    print(groups.labels)
    print(groups.centers.round())
    print(groups.spread.to_string(decimals=1))
    print(groups.finished)
    print(groups.label([28.0, 95.0]))

    # Another seed starts from other rows. The smallest spread is the best one.
    let best = groups
    for seed in 1..5:
        let next = cluster.kmeans(animals, 3, seed=seed)
        if next.spread < best.spread:
            best := next
    print(best.labels)
