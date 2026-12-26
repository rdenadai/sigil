# Versions of a `PersistentVector`: `list.sl` does the same with a list.

import std.chrono.time as time
from std.data.collections import PersistentVector
from common import bytes, calls, expected, initial, workload

fn verify(values: PersistentVector[int64], size: int64, generation: int64, updates: int64, stride: int64) -> int64:
    assert values.len() == size
    let sum: int64 = 0
    for index in 0..size:
        let value = values.get(index)
        assert value == expected(index, generation, updates, stride)
        sum += value
    return sum

fn read(values: PersistentVector[int64]) -> int64:
    let sum: int64 = 0
    for index in 0..values.len():
        sum += values.get(index)
    return sum

fn main() -> None:
    let work = workload()
    let stride = work.size // work.updates
    let values = PersistentVector[int64](initial(work.size))
    let versions: list[PersistentVector[int64]] = []
    let calls_before = calls()
    let bytes_before = bytes()

    let started = time.monotonic()
    for round in 0..work.rounds:
        if work.keeps_versions:
            versions.append(values)
        for slot in 0..work.updates:
            let index = slot * stride + round % stride
            values := values.set(index, round + 1)
    let updated = started.elapsed().nanoseconds()

    let calls_after = calls()
    let bytes_after = bytes()
    let reading = time.monotonic()
    let read_sum = read(values)
    let was_read = reading.elapsed().nanoseconds()

    let last = verify(values, work.size, work.rounds, work.updates, stride)
    assert last == read_sum
    let older: int64 = 0
    for generation, version in versions:
        older += verify(version, work.size, generation, work.updates, stride)
    print(`{updated} {was_read} {calls_after - calls_before} {bytes_after - bytes_before}`)
    print(`{last} {older} {versions.len()}`)
