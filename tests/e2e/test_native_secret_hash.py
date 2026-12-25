"""Nobody outside can choose keys that share a slot of a map, and a program does not see that the hash has a secret.

Coverage program: docs/examples/03-advanced/16f-equality-and-hashing.sl.
"""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_with_asan
from tests.e2e.tasks.c_harness import RUNTIME, build_c, run_binary

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# Texts whose public hash would give one slot in an index of 2048 places, when the slot came from it alone.
CROWD = r"""
#include "containers_internal.h"

static long compared;

static uint8_t equals(const void *left, const void *right) {
    ++compared;
    return sigil_string_equals(*(sigil_string *const *)left, *(sigil_string *const *)right);
}
static uint64_t hash(const void *slot) { return sigil_string_hash(*(sigil_string *const *)slot); }
static void release(void *slot) { sigil_string_release(*(sigil_string **)slot); }

static uint64_t old_slot(uint64_t hash) {
    hash ^= hash >> 32;
    return ((hash * 0x9e3779b97f4a7c15ULL) >> 32) & 2047;
}

int main(void) {
    sigil_type_ops ops = {.size = 8, .alignment = 8, .release = release, .equals = equals, .hash = hash, .shared = 1};
    sigil_set *set = sigil_set_new(&ops, NULL, 0);
    for (int number = 0; sigil_set_len(set) < 1000; ++number) {
        char text[16];
        int length = snprintf(text, sizeof(text), "key%d", number);
        sigil_string *key = sigil_string_from_utf8((const uint8_t *)text, (uint64_t)length, NULL);
        if (old_slot(sigil_string_hash(key)) == 0) sigil_set_add(set, &key);
        else sigil_string_release(key);
    }
    printf("%ld\n", compared);
    sigil_set_release(set);
    return 0;
}
"""


def test_texts_that_shared_a_slot_are_spread(tmp_path: Path) -> None:
    result = run_binary(build_c(tmp_path, CROWD, sorted(RUNTIME.glob("*.c")), asan=True))
    assert (result.returncode, result.stderr) == (0, "")
    # Each text was compared with all the others, 499,500 times.
    assert int(result.stdout) < 5000


# The arguments are the second numbers of pairs whose first ones are 0, 1, and so on.
PAIRS = """import std.system.env as env
from std.data.collections import PersistentSet

extern 'C' fn clock() -> int64

fn spent(seconds: list[int64]) -> int64:
    let least: int64 = 1000000000
    for _ in 0..3:
        let pairs: KIND = START
        unsafe:
            let started = clock()
        for at in 0..seconds.len():
            ADD
        unsafe:
            least := min(least, clock() - started)
        assert pairs.len() == seconds.len()
    return least

fn main() -> None:
    for list_of in env.args():
        let seconds: list[int64] = []
        for number in list_of.split(','):
            seconds.append(int64(number))
        print(hash((int64(0), seconds.get(0))) == hash((int64(1), seconds.get(1))))
        print(spent(seconds))
"""
START, PRIME = 1469598103934665603, 1099511628211


def signed(value: int) -> int:
    value %= 2**64
    return value - 2**64 if value >= 2**63 else value


@pytest.mark.parametrize(
    ("kind", "start", "add"),
    [
        ("set[tuple[int64, int64]]", "{}", "pairs.add((at, seconds.get(at)))"),
        (
            "PersistentSet[tuple[int64, int64]]",
            "PersistentSet[tuple[int64, int64]]({})",
            "pairs := pairs.add((at, seconds.get(at)))",
        ),
    ],
    ids=["set", "persistent"],
)
def test_pairs_with_one_public_hash_are_spread(tmp_path: Path, kind: str, start: str, add: str) -> None:
    # The public hash of a pair is `(start * prime ^ first) * prime ^ second`, so all of these have the hash 5.
    alike = [signed((START * PRIME ^ first) * PRIME ^ 5) for first in range(4000)]
    program = tmp_path / "program.sl"
    program.write_text(PAIRS.replace("KIND", kind).replace("START", start).replace("ADD", add))
    assert (done := compile_program(program, tmp_path / "build")).returncode == 0, done.stderr
    lists = [",".join(map(str, numbers)) for numbers in (range(4000), alike)]
    result = subprocess.run([tmp_path / "build/program", *lists], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    first, usual, second, crowded = result.stdout.split()
    assert (first, second) == ("false", "true")
    # Without the secret it was 200 times slower and more.
    assert int(crowded) < 20 * (int(usual) + 100), result.stdout


VISIBLE = """import std.formats.json as json
from std.data.collections import MultiMap, PersistentMap, PersistentSet

record Point:
    x: int32
    name: string

@derive(Hashable)
class Tag:
    pub name: string

    pub fn new(name: string):
        self.name = name

# One object keeps its hash from the start, and another one computes it inside of the map.
class Kept:
    pub name: string
    pub number: int64

    pub fn new(name: string, number: int64):
        self.name = name
        self.number = number

    pub fn equals(self, other: Self) -> bool:
        return self.name == other.name

    pub fn hash(self) -> int64:
        return self.number != 0 ? self.number : hash(self.name)

fn main() -> Result[None, Error]:
    print(`{hash('')} {hash('ana')} {hash('olá')} {hash(int64(7))}`)
    print(hash((int64(1), 'ana')))
    let point = Point { x: 1, name: 'ana' }
    print(`{hash(point)} {hash(0..3)} {hash(1.5)} {hash(Tag('ana'))}`)
    let counts: map[string, int32] = {}
    let names: set[string] = {}
    let several = MultiMap[string, int32]()
    for number in 0..40:
        counts.set(`key{number}`, number)
        names.add(`key{number * 7 % 40}`)
        several.add(`key{number % 9}`, number)
    for number in 0..40:
        if number % 3 == 0:
            counts.remove(`key{number}`)
            names.remove(`key{number}`)
    print(counts)
    print(names)
    print(try json.dump(counts))
    print(several.to_list())
    let kept = PersistentMap[string, int32](counts)
    let seen = PersistentSet[string](names)
    print(`{hash(kept)} {hash(seen)} {kept == PersistentMap[string, int32](counts)}`)
    for entry in kept.iter():
        print(entry.key)
    for name in seen.iter():
        print(name)
    let first: set[Kept] = {Kept('ana', hash('ana')), Kept('ana', 0)}
    let points = {Point { x: 1, name: 'ana' }: 1, Point { x: 1, name: 'ana' }: 2}
    let trees: map[PersistentSet[string], int32] = {seen: 1}
    trees.set(PersistentSet[string]({}).add('x'), 2)
    print(`{first.len()} {points.len()} {trees.get(PersistentSet[string](names), 0)}`)
    return Ok(None)
"""


def test_a_program_sees_the_same_in_every_run(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text(VISIBLE)
    assert (done := compile_program(program, tmp_path / "build")).returncode == 0, done.stderr
    runs = [subprocess.run([tmp_path / "build/program"], capture_output=True, text=True, timeout=60) for _ in range(8)]
    assert {(run.returncode, run.stderr) for run in runs} == {(0, "")}
    assert len({run.stdout for run in runs}) == 1

    def of_text(text: str) -> int:
        value = START
        for byte in text.encode():
            value = (value ^ byte) * PRIME % 2**64
        return value

    lines = runs[0].stdout.splitlines()
    assert lines[0] == " ".join(str(signed(number)) for number in (*map(of_text, ("", "ana", "olá")), 7))
    assert lines[1] == str(signed((START * PRIME ^ 1) * PRIME ^ of_text("ana")))
    assert lines[-1] == "1 1 1"
    run_with_asan(tmp_path, VISIBLE, runs[0].stdout)


SECRET = r"""
%s
#include "hash.c"

#include <stdio.h>

int main(void) {
    uint8_t bytes[32];
    for (int index = 0; index < 32; ++index) bytes[index] = (uint8_t)index;
    printf("%%llx %%llx\n", (unsigned long long)sigil_hash_secret[0], (unsigned long long)sigil_hash_secret[4]);
    memcpy(sigil_hash_secret, bytes, 16);
    for (size_t length = 0; length <= 32; ++length) {
        printf("%%llu\n", (unsigned long long)sigil_hash_bytes(bytes, length));
    }
    return 0;
}
"""
# The system can refuse to give random bytes.
REFUSES = """#define getrandom refused
#include <stddef.h>
#include <sys/types.h>
static ssize_t refused(void *bytes, size_t length, unsigned flags) { (void)bytes, (void)length, (void)flags; return -1; }
"""


def siphash(key: bytes, data: bytes, compressions: int = 1, finals: int = 3) -> int:
    k0, k1 = struct.unpack("<QQ", key)
    v = [k0 ^ 0x736F6D6570736575, k1 ^ 0x646F72616E646F6D, k0 ^ 0x6C7967656E657261, k1 ^ 0x7465646279746573]

    def add(into: int, other: int, count: int, half: int) -> None:
        v[into] = (v[into] + v[other]) % 2**64
        v[other] = (v[other] << count | v[other] >> 64 - count) % 2**64 ^ v[into]
        if half:
            v[into] = (v[into] << 32 | v[into] >> 32) % 2**64

    def rounds(count: int) -> None:
        for _ in range(count):
            add(0, 1, 13, 1)
            add(2, 3, 16, 0)
            add(0, 3, 21, 0)
            add(2, 1, 17, 1)

    padded = data + bytes(7 - len(data) % 8) + bytes([len(data) % 256])
    for (word,) in struct.iter_unpack("<Q", padded):
        v[3] ^= word
        rounds(compressions)
        v[0] ^= word
    v[2] ^= 0xFF
    rounds(finals)
    return v[0] ^ v[1] ^ v[2] ^ v[3]


@pytest.mark.parametrize("start", ["", REFUSES], ids=["getrandom", "refused"])
def test_each_process_has_its_own_secret(tmp_path: Path, start: str) -> None:
    binary = build_c(tmp_path, SECRET % start, [], asan=True)
    runs = [run_binary(binary) for _ in range(4)]
    assert {(run.returncode, run.stderr) for run in runs} == {(0, "")}
    secrets = [run.stdout.splitlines()[0].split() for run in runs]
    assert len({word for words in secrets for word in words}) == 8
    # The example of the authors, and then the variant with fewer rounds.
    data = bytes(range(32))
    assert siphash(data[:16], data[:15], 2, 4) == 0xA129CA6149BE45E5
    assert [int(line) for line in runs[0].stdout.splitlines()[1:]] == [siphash(data[:16], data[:n]) for n in range(33)]
