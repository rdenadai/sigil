"""Native behaviour of `std.numbers.random`, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/26-random.sl.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = "import std.numbers.random as random\nfrom std.numbers.random import Rng\n\n"
SMALLEST, LARGEST = -(2**63), 2**63 - 1
WORD = 2**64 - 1


def program(body: str) -> str:
    return f"{HEADER}fn main() -> None:\n" + "".join(f"    {line}\n" for line in body.strip().splitlines())


def split_mix(state: int) -> Iterator[int]:
    while True:
        state = (state + 0x9E3779B97F4A7C15) & WORD
        mixed = ((state ^ (state >> 30)) * 0xBF58476D1CE4E5B9) & WORD
        mixed = ((mixed ^ (mixed >> 27)) * 0x94D049BB133111EB) & WORD
        yield mixed ^ (mixed >> 31)


def rotated(value: int, count: int) -> int:
    return ((value << count) | (value >> (64 - count))) & WORD


def xoshiro(state: list[int]) -> Iterator[int]:
    a, b, c, d = state
    while True:
        yield (rotated((b * 5) & WORD, 7) * 9) & WORD
        c, d, shifted = c ^ a, d ^ b, (b << 17) & WORD
        b, a, c, d = b ^ c, a ^ d, c ^ shifted, rotated(d, 45)


class Model:
    """The values of a seed as docs/lang/std/numbers/random.md promises them, written without the module."""

    def __init__(self, seed: int) -> None:
        words = split_mix(seed & WORD)
        self.words = xoshiro([next(words) for _ in range(4)])

    def int_between(self, low: int, high: int) -> int:
        if high - low > LARGEST:
            signed = ((word ^ 2**63) - 2**63 for word in self.words)
            return next(number for number in signed if low <= number <= high)
        mask = 2 ** (high - low).bit_length() - 1
        return low + next(word & mask for word in self.words if word & mask <= high - low)

    def shuffle(self, items: list[int]) -> None:
        for last in range(len(items) - 1, 0, -1):
            other = self.int_between(0, last)
            items[last], items[other] = items[other], items[last]

    def sample(self, items: list[int], count: int) -> list[int]:
        rest = [*items]
        for index in range(count):
            other = self.int_between(index, len(rest) - 1)
            rest[index], rest[other] = rest[other], rest[index]
        return rest[:count]


def take(values: Iterator[int], count: int) -> list[int]:
    return [next(values) for _ in range(count)]


def test_the_model_gives_the_published_values() -> None:
    # The vector for the seed 1234567 that ports of splitmix64.c share, and the one of xoshiro256** for [1, 2, 3, 4]
    # in the tests of the Rust crate rand_xoshiro. Both come from the C code of the authors.
    assert take(split_mix(1234567), 5) == [
        6457827717110365317,
        3203168211198807973,
        9817491932198370423,
        4593380528125082431,
        16408922859458223821,
    ]
    assert take(xoshiro([1, 2, 3, 4]), 10) == [
        11520,
        0,
        1509978240,
        1215971899390074240,
        1216172134540287360,
        607988272756665600,
        16172922978634559625,
        8476171486693032832,
        10595114339597558777,
        2904607092377533576,
    ]


RANGES = [
    (SMALLEST, LARGEST),
    (SMALLEST, 0),
    (-1, LARGEST),
    (0, LARGEST),
    (SMALLEST, -1),
    (1, 6),
    (-3, 3),
    (0, 1),
    (0, 2**32),
    (LARGEST - 2, LARGEST),
    (SMALLEST, SMALLEST + 4),
]


@pytest.mark.parametrize("optimize", [False, True])
def test_a_seed_gives_the_values_that_are_promised(tmp_path: Path, optimize: bool) -> None:
    seeds = [0, 1, -1, 42, SMALLEST, LARGEST]
    draws = "\n".join(f"    print(rng.int_between({low}, {high}))" for low, high in RANGES)
    source = f"{HEADER}fn show(rng: Rng) -> None:\n{draws}\n{draws}\n    print(rng.float())\n    print(rng.bool())\n\n"
    source += "fn main() -> None:\n" + "".join(f"    show(random.seeded({seed}))\n" for seed in seeds)
    lines = run_program(tmp_path, source, optimize=optimize).stdout.splitlines()
    expected: list[object] = []
    for seed in seeds:
        model = Model(seed)
        expected += [model.int_between(low, high) for low, high in RANGES * 2]
        expected += [(next(model.words) >> 11) / 2**53, next(model.words) >> 63 == 1]
    assert len(lines) == len(expected)
    for line, value in zip(lines, expected, strict=True):
        assert float(line) == value if isinstance(value, float) else line == str(value).lower()


def test_lists_are_mixed_as_promised(tmp_path: Path) -> None:
    body = """
let rng = random.seeded(7)
let items = [1, 2, 3, 4, 5, 6, 7, 8]
rng.shuffle(items)
print(items)
print(rng.sample(items, 3))
print(rng.sample(items, 8))
print(rng.sample(items, 0))
print(items)
print(rng.choice(items))
"""
    model, items = Model(7), [*range(1, 9)]
    model.shuffle(items)
    expected = [items, model.sample(items, 3), model.sample(items, 8), [], items, items[model.int_between(0, 7)]]
    run_asan(tmp_path, program(body), "".join(f"{value}\n" for value in expected))


def test_elements_that_own_memory_are_moved_and_shared(tmp_path: Path) -> None:
    source = f"""{HEADER}class Card:
    pub name: string

    pub fn new(name: string):
        self.name = name

fn main() -> None:
    let rng = random.from_system()
    let names = ['one', 'two', 'three']
    for _ in 0..20:
        rng.shuffle(names)
    names.sort()
    print(names)
    let cards = [Card('ace'), Card('king')]
    rng.shuffle(cards)
    let drawn = rng.sample(cards, 2)
    drawn.get(0).name := 'joker'
    print(cards.get(0).name == 'joker' or cards.get(1).name == 'joker')
    print(rng.choice([[1, 2]]))
    let empty: list[string] = []
    rng.shuffle(empty)
    print(rng.sample(empty, 0))
"""
    run_asan(tmp_path, source, "[one, three, two]\ntrue\n[1, 2]\n[]\n")


def test_no_number_is_favored(tmp_path: Path) -> None:
    # A remainder of 64 bits would give 62 % of the values to the lower half of this range.
    last = 3 * 2**62 - 1 - 2**63
    body = f"""
let rng = random.seeded(11)
let lower: int64 = 0
let faces = [0, 0, 0, 0, 0, 0]
let floats: float64 = 0.0
let heads: int64 = 0
for _ in 0..60000:
    if rng.int_between({SMALLEST}, {last}) < {SMALLEST + 3 * 2**61}:
        lower += 1
    let face = rng.int_between(0, 5)
    faces.set(face, faces.get(face) + 1)
    floats += rng.float()
    if rng.bool():
        heads += 1
print(lower)
print(faces.get(0))
print(faces.get(1))
print(faces.get(2))
print(faces.get(3))
print(faces.get(4))
print(faces.get(5))
print(heads)
print(floats / 60000.0)
"""
    result = run_program(tmp_path, program(body))
    lower, *faces, heads, mean = result.stdout.split()
    # Five standard deviations; the seed is fixed, so the numbers are the same in each run.
    assert abs(int(lower) - 30000) < 620
    assert all(abs(int(face) - 10000) < 460 for face in faces)
    assert abs(int(heads) - 30000) < 620
    assert abs(float(mean) - 0.5) < 0.006


@pytest.mark.parametrize(
    ("call", "clause"),
    [
        ("choice(empty)", "requires items.len() > 0"),
        ("sample([1, 2], 3)", "requires 0 <= count <= items.len()"),
        ("sample([1, 2], empty.len() - 1)", "requires 0 <= count <= items.len()"),
        ("int_between(empty.len() + 1, empty.len())", "requires low <= high"),
    ],
)
def test_a_call_without_an_answer_names_the_caller(tmp_path: Path, call: str, clause: str) -> None:
    result = run_program(tmp_path, program(f"let empty: list[int32] = []\nprint(random.seeded(1).{call})"))
    assert result.returncode != 0
    assert f"contract violated: {clause}" in result.stderr
    assert "caller: program.sl:6" in result.stderr


def test_the_system_gives_seeds_and_secure_bytes(tmp_path: Path) -> None:
    source = f"""{HEADER}fn size(count: int64) -> int64:
    return match random.secure_bytes(count):
        Ok(bytes) => bytes.len()
        Err(error) => error.reason == random.RandomReason.InvalidArgument ? -1 : -2

fn main() -> Result[None, random.RandomError]:
    print(random.from_system().int_between({SMALLEST}, {LARGEST}) == random.from_system().int_between({SMALLEST}, {LARGEST}))
    print(size(0))
    print(size(1000000))
    let first = try random.secure_bytes(32)
    let second = try random.secure_bytes(32)
    let same = 0
    for index in 0..32:
        if first.get(index) == second.get(index):
            same += 1
    print(same < 32)
    print(size(-1))
    return Ok(None)
"""
    run_asan(tmp_path, source, "false\n0\n1000000\ntrue\n-1\n")


def test_main_reports_the_error(tmp_path: Path) -> None:
    source = f"{HEADER}fn main() -> Result[None, random.RandomError]:\n    let key = try random.secure_bytes(-1)\n    return Ok(None)\n"
    result = run_program(tmp_path, source)
    assert result.returncode == 1
    assert result.stderr == "random error [InvalidArgument]: secure_bytes: count must not be negative\n"


def test_a_seed_works_at_compile_time_and_the_system_does_not(tmp_path: Path) -> None:
    result = run_program(tmp_path, program("print(comptime random.seeded(42).int_between(1, 1000))"))
    assert result.stdout == f"{Model(42).int_between(1, 1000)}\n", result.stderr
    result = run_program(tmp_path, program("print(comptime random.from_system().int_between(1, 6))"))
    assert "E0406" in result.stderr


def test_each_worker_has_a_generator_of_its_own(tmp_path: Path) -> None:
    source = """
import std.numbers.random as random
import std.concurrent.worker as worker

fn total(seed: int64) -> int64:
    let rng = random.seeded(seed)
    let sum: int64 = 0
    for _ in 0..1000:
        sum += rng.int_between(1, 6)
    return sum

async fn main() -> Result[None, worker.WorkerError]:
    let first = try worker.spawn(total, 1)
    let second = try worker.spawn(total, 1)
    let one = try await worker.join(first)
    print(one == total(1) and one == try await worker.join(second))
    return Ok(None)
"""
    run_asan(tmp_path, source, "true\n")


def test_tasks_draw_from_their_own_or_a_shared_generator(tmp_path: Path) -> None:
    require_libuv()
    source = """
import std.numbers.random as random
import std.chrono.time as time
from std.numbers.random import RandomError, Rng

async fn draws(rng: Rng, count: int32, pause: float64) -> list[int64]:
    let values: list[int64] = []
    for _ in 0..count:
        values.append(rng.int_between(1, 1000000))
        await time.sleep(time.milliseconds(pause))
    return values

async fn token() -> Result[int64, RandomError]:
    let bytes = try random.secure_bytes(16)
    await time.sleep(time.milliseconds(1))
    return Ok(bytes.len())

fn sorted(values: list[int64]) -> list[int64]:
    values.sort()
    return values

async fn main() -> Result[None, RandomError]:
    let alone = await draws(random.seeded(7), 6, 0)
    let first = spawn(draws(random.seeded(7), 6, 3))
    let second = spawn(draws(random.seeded(7), 6, 1))
    print((await first) == alone and (await second) == alone)
    let rng = random.seeded(7)
    let one = spawn(draws(rng, 3, 2))
    let other = spawn(draws(rng, 3, 1))
    let shared = await one
    for value in await other:
        shared.append(value)
    print(sorted(shared) == sorted(alone))
    print(try await token())
    return Ok(None)
"""
    run_asan(tmp_path, source, "true\ntrue\n16\n")
