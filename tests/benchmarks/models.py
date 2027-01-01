"""The same work as each program, in Python: it says what the program must print.

Nothing here is shared with the compiler, so a wrong optimization cannot change both. A model may take a shorter way
to the same value.

    python tests/benchmarks/models.py collatz 1000
"""

from __future__ import annotations

import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterator
from itertools import accumulate, islice
from math import sqrt

PRIME = 1000000007


def randoms() -> Iterator[int]:
    seed = 1
    while True:
        seed = (seed * 1103515245 + 12345) % 2147483648
        yield seed


def folded(values: Iterator[int] | list[int]) -> int:
    checksum = 0
    for value in values:
        checksum = (checksum * 31 + value) % PRIME
    return checksum


def collatz(size: int) -> str:
    known = {1: 0}
    for start in range(1, size + 1):
        path = []
        n = start
        while n not in known:
            path.append(n)
            n = 3 * n + 1 if n % 2 else n // 2
        for steps, seen in enumerate(reversed(path), start=known[n] + 1):
            known[seen] = steps
    lengths = [known[start] for start in range(1, size + 1)]
    return f"{sum(lengths)} {max(lengths)}"


def scan(rounds: int) -> str:
    values = [seed % 1000 for seed in islice(randoms(), 4096)]
    totals = []
    for _ in range(rounds):
        totals.append(sum(values) + sum(value < 500 for value in values))
        values = [total % 1000 for total in accumulate(values)]
    return str(folded(totals))


def sort_search(size: int) -> str:
    source = randoms()
    values = sorted(islice(source, size))
    return str(folded([bisect_left(values, wanted) for wanted in islice(source, size)]))


def histogram(size: int) -> str:
    def count(keys: int) -> int:
        counts: dict[int, int] = {}
        for seed in islice(randoms(), size):
            key = seed // 8 % keys
            counts[key] = counts.get(key, 0) + 1
        return folded([key * number for key, number in counts.items()])

    return f"{count(100)} {count(50000)}"


def graph_bfs(size: int) -> str:
    source = randoms()
    edges = [[seed // 8 % size for seed in islice(source, 4)] for _ in range(size)]
    distances = {0: 0}
    level = [0]
    while level:
        found = []
        for node in level:
            for other in edges[node]:
                if other not in distances:
                    distances[other] = distances[node] + 1
                    found.append(other)
        level = found
    return f"{len(distances)} {folded([distances.get(node, -1) + 1 for node in range(size)])}"


def text_parse(size: int) -> str:
    return str(
        folded(
            [seed // 8 % 1000 + (0 if seed % 3 == 0 else number) for number, seed in enumerate(islice(randoms(), size))]
        )
    )


def integer_text(size: int) -> str:
    seeds = enumerate(islice(randoms(), size))
    return str(folded(len(f"{i},{seed % 1000},{(seed - 1073741824) * 4294967291}") for i, seed in seeds))


def invariant_text(size: int) -> str:
    return str(folded([128 + index for index in range(size)]))


def text_scan(rounds: int) -> str:
    text = "the quick brown fox jumps over the lazy dog, maçã " * 2000
    scanned = folded([index if letter == " " else 1 for index, letter in enumerate(text) if letter in " ç"])
    return str(folded([scanned + index for index in range(rounds)]))


def objects(rounds: int) -> str:
    # In round `r` an object has moved `r` times, so each step adds `2 * r`.
    return str(folded([(start + rounds * (rounds - 1)) % 1000003 + rounds for start in range(1000)]))


def calls(size: int) -> str:
    deep, after = 0, 1
    for _ in range(size):
        deep, after = after, deep + after
    # `value * 31 + size`, repeated: a power of 31 and a geometric series.
    times = deep * 4
    power = pow(31, times, PRIME)
    last = (power + size * (power - 1) * pow(30, -1, PRIME)) % PRIME
    return f"{deep} {last}"


def results(size: int) -> str:
    good = [value for value in range(size) if value % 7 not in {0, 6}]
    return f"{sum(4 * value + 2 for value in good)} {size - len(good)}"


def matrix_product(size: int) -> str:
    a, b = ([[(i * factor + j) % 10 for j in range(size)] for i in range(size)] for factor in (3, 7))
    columns = list(zip(*b, strict=True))
    product = [[sum(x * y for x, y in zip(row, column, strict=True)) for column in columns] for row in a]
    return f"{sum(map(sum, product))} {sum(value * value for row in product for value in row)}"


def nbody(steps: int) -> str:
    # The operations are in the order of the program, since a sum of floats depends on it.
    places = [
        [0.0, 0.0, 0.0],
        [4.841431, -1.160320, -0.103622],
        [8.343366, 4.124798, -0.403523],
        [12.894369, -15.111151, -0.223307],
        [15.379697, -25.919314, 0.179258],
    ]
    speeds = [
        [0.0, 0.0, 0.0],
        [0.606326, 2.811986, -0.025218],
        [-1.010774, 1.825662, 0.008415],
        [1.082791, 0.868713, -0.010832],
        [0.979090, 0.594698, -0.034755],
    ]
    mass = [39.478417, 0.037693, 0.011286, 0.001723, 0.002033]
    pairs = [(i, j) for i in range(5) for j in range(i + 1, 5)]
    for _ in range(steps):
        for i, j in pairs:
            dx, dy, dz = (p - q for p, q in zip(places[i], places[j], strict=True))
            square = dx * dx + dy * dy + dz * dz
            force = 0.01 / (square * sqrt(square))
            for axis, distance in enumerate((dx, dy, dz)):
                speeds[i][axis] -= distance * mass[j] * force
                speeds[j][axis] += distance * mass[i] * force
        for place, speed in zip(places, speeds, strict=True):
            for axis in range(3):
                place[axis] += 0.01 * speed[axis]
    total = 0.0
    for i in range(5):
        x, y, z = speeds[i]
        total += 0.5 * mass[i] * (x * x + y * y + z * z)
        for j in range(i + 1, 5):
            dx, dy, dz = (p - q for p, q in zip(places[i], places[j], strict=True))
            total -= mass[i] * mass[j] / sqrt(dx * dx + dy * dy + dz * dz)
    return repr(total)


def word_count(size: int) -> str:
    counts = Counter(f"word-{seed // 8 % 5000}" for seed in islice(randoms(), size))
    groups: dict[int, list[str]] = {}
    for word, count in counts.items():
        groups.setdefault(count, []).append(word)
    ordered = ((count, word) for count, words in groups.items() for word in sorted(words))
    return f"{len(counts)} {folded([count + len(word) + int(word[5:]) for count, word in ordered])}"


def trees(rounds: int) -> str:
    def total(depth: int, value: int) -> int:
        # The nodes `below` levels down have the values from `value * 2**below` on, `2**below` of them.
        widths = [2**below for below in range(depth + 1)]
        return sum(width * width * value + width * (width - 1) // 2 for width in widths)

    return f"{folded([total(10, start) for start in range(rounds)])} {total(14, 1)}"


# Each program with its model, a size for the tests, and one that runs for some tenths of a second.
WORKLOADS: dict[str, tuple[Callable[[int], str], int, int]] = {
    "array_scan": (scan, 3, 2500),
    "calls": (calls, 15, 36),
    "collatz": (collatz, 1000, 1000000),
    "graph_bfs": (graph_bfs, 500, 300000),
    "graph_bfs_flat": (graph_bfs, 500, 300000),
    "histogram": (histogram, 2000, 2000000),
    "integer_text": (integer_text, 200, 500000),
    "list_scan": (scan, 3, 2500),
    "matrix_product": (matrix_product, 12, 400),
    "nbody": (nbody, 100, 150000),
    "objects": (objects, 5, 10000),
    "objects_scalar": (objects, 5, 10000),
    "results": (results, 1000, 20000000),
    "sort_search": (sort_search, 500, 700000),
    "text_parse": (text_parse, 200, 300000),
    "text_parse_cached": (invariant_text, 200, 300000),
    "text_parse_repeated": (invariant_text, 200, 300000),
    "text_scan": (text_scan, 3, 400),
    "trees": (trees, 20, 2500),
    "word_count": (word_count, 2000, 1500000),
}


if __name__ == "__main__":
    print(WORKLOADS[sys.argv[1]][0](int(sys.argv[2])))
