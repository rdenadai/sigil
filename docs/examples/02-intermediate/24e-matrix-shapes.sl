# Create, join, rearrange, and search matrices

import std.numbers.matrix as matrix

fn main() -> None:
    print(matrix.arange[int32](0, 10, 3))
    print(matrix.linspace(0, 1, 5))

    let first: Matrix[int32] = m![[1, 2], [3, 4]]
    let second = first * 10

    # concatenate joins along an axis that exists, and stack along a new one.
    print(matrix.concatenate([first, second], 0))
    print(matrix.concatenate([first, second], 1))
    print(matrix.stack([first, second], 0).shape())

    print(first.flip(1))
    print(first.repeat(2, axis=0))
    print(first.sum(axis=1).squeeze(1))

    # The diagonal, its sum, and a matrix with a diagonal of its own.
    print(first.diagonal())
    print(first.diagonal().sum())
    print(matrix.where(matrix.eye[bool](2), m![5, 6], 0))

    # nonzero gives the indices of each true element, one row for each.
    print(matrix.greater(second, 15).nonzero())
    let limits = m![3, 1, 2, 3, 1].unique()
    print(limits)
    print(limits.searchsorted(m![0, 2, 2.5, 9]))

    let sums = m![0.1, 0.2] + 0.2
    print(matrix.isclose(sums, m![0.3, 0.4]).all())
