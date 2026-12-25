from std.collections import PersistentVector
import std.time as time
from common import expected, initial, rss_kib, workload

fn verify(values: PersistentVector[int64], size: int64, generation: int64, updates: int64, stride: int64) -> int64:
    assert values.len() == size
    let sum: int64 = 0
    for index in 0..size:
        let value = values.get(index)
        assert value == expected(index, generation, updates, stride)
        sum += value
    return sum

fn main() -> None:
    let work = workload()
    let stride = work.size // work.updates
    let values = PersistentVector[int64](initial(work.size))
    let history: list[PersistentVector[int64]] = []
    let initial_rss = rss_kib(work.read_rss)

    let started = time.monotonic()
    for round in 0..work.rounds:
        if work.save_history:
            history.append(values)
        for slot in 0..work.updates:
            let index = slot * stride + round % stride
            values := values.set(index, round + 1)
    let elapsed = started.elapsed().nanoseconds()

    let retained_rss = rss_kib(work.read_rss)
    let final_sum = verify(values, work.size, work.rounds, work.updates, stride)
    let older_sum: int64 = 0
    for generation, snapshot in history:
        older_sum += verify(snapshot, work.size, generation, work.updates, stride)
    print(`{elapsed} {initial_rss} {retained_rss} {final_sum} {older_sum} {history.len()}`)
