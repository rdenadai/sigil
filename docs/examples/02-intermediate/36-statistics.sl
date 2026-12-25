# std.numbers.stats: a summary of numbers, how two rows move together, and how far apart things are.
import std.numbers.stats as stats
from std.numbers.stats import Distance

fn main() -> None:
    # One slow answer moves the mean, and hardly the median.
    let times = [12.0, 15.0, 11.0, 90.0]
    print(`mean {stats.mean(times)}, median {stats.median(times)}`)
    print(`three of four took less than {stats.quantile(times, 0.75)} ms`)

    let summary = stats.describe(times)
    print(`{summary.count} values from {summary.min} to {summary.max}`)

    # The four are all there are, or a sample of many more.
    print(stats.variance([1, 2, 3, 4]))
    print(stats.variance([1, 2, 3, 4], sample=true))

    let hours = [1, 2, 3, 4]
    print(stats.correlation(hours, [10, 20, 30, 40]))
    print(stats.correlation(hours, [9, 6, 5, 0]) < -0.9)

    print(stats.distance([1.0, 2.0], [4.0, 6.0]))
    print(stats.distance([1.0, 2.0], [4.0, 6.0], kind=Distance.Manhattan))

    # Rows of a matrix: one column for the length, and one for the width.
    let known = m![[5.0, 3.4], [6.6, 3.0]]
    print(stats.distances(known, m![[5.0, 3.0]], Distance.Chebyshev))
    let nearest = stats.distances(m![[6.0, 3.0]], known).argmin()
    print(['setosa', 'virginica'].get(nearest))

    # The median of each row, and the quantiles of each column.
    let shifts = m![[8, 3, 4], [1, 9, 2]]
    print(shifts.median(axis=1))
    print(shifts.quantile(0.5, axis=0))
