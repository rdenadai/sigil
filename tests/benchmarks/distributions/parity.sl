# The instrumented generator of stream.sl against std.numbers.random: every raw word, the old float() and bounded
# integers, and interleaved use. int_between over all of int64 returns the raw word. Prints `parity ok` or stops.

import std.numbers.random as random
from stream import seeded

const LOWEST: int64 = -9223372036854775807 - 1
const HIGHEST: int64 = 9223372036854775807

fn main() -> None:
    let seeds: list[int64] = [0, 1, 7, 42, -1, -42, HIGHEST, LOWEST, 1234567890123]
    for seed in seeds:
        let ours = seeded(seed)
        let theirs = random.seeded(seed)
        for index in int64(0)..10000:
            assert_eq(ours.peek(), theirs.int_between(LOWEST, HIGHEST))
            ours.draw()
            assert_eq(ours.float(), theirs.float())
            assert_eq(ours.int_between(0, index), theirs.int_between(0, index))
            assert_eq(ours.int_between(-5, 1000000), theirs.int_between(-5, 1000000))
            assert_eq(ours.int_between(LOWEST, 1), theirs.int_between(LOWEST, 1))
    print('parity ok')
