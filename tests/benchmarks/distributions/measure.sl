# Time the draws of one method, for measure.py. Arguments: mode, method, count, trials, and the float parameters.
# `method` is one of the eleven, `uniform` (float() of this prototype), `production` (float() of std.numbers.random),
# `bernoulli` (a loop of `trials` float() below p) or `clock` (nothing, to see what the timing costs).
# Mode `calls` times each call and prints the 50th, 99th and 99.9th percentile and the largest, in ns. Mode `loop`
# times all calls together, keeps nothing, and prints ns per call and the peak resident memory in KiB.

import std.chrono.time as time
import std.files.fs as fs
import std.numbers.random as random
import std.system.env as env
from dispatch import call
from stream import Stream, seeded

fn taken(stream: Stream, production: random.Rng, method: string, reals: list[float64], trials: int64) -> float64:
    if method == 'clock':
        return 0.0
    if method == 'uniform':
        return stream.float()
    if method == 'production':
        return production.float()
    if method == 'bernoulli':
        let successes: int64 = 0
        let probability = reals.get(0)
        for trial in int64(0)..trials:
            if stream.float() < probability:
                successes += 1
        return float64(successes)
    return match call(stream, method, reals, trials):
        Ok(value) => value.whole ? float64(value.integer) : value.real
        Err(error) => 0.0

fn peak_kib() -> string:
    return match fs.read_text('/proc/self/status'):
        Ok(text) => peak_line(text)
        Err(error) => '0'

fn peak_line(text: string) -> string:
    for line in text.split('\n'):
        if line.starts_with('VmHWM:'):
            return line.replace('VmHWM:', '').replace('kB', '').trim()
    return '0'

fn main() -> None:
    let arguments = env.args()
    let mode = arguments.get(0)
    let method = arguments.get(1)
    let count = int64(arguments.get(2))
    let trials = int64(arguments.get(3))
    let reals: list[float64] = []
    for place in int64(4)..arguments.len():
        reals.append(float64(arguments.get(place)))
    let stream = seeded(1)
    let production = random.seeded(1)
    let total: float64 = 0.0
    if mode == 'loop':
        let started = time.monotonic()
        for index in int64(0)..count:
            stream.reset()
            total += taken(stream, production, method, reals, trials)
        let spent = float64(started.elapsed().nanoseconds()) / float64(count)
        print(`{spent} {peak_kib()} {total}`)
    else:
        let spent: list[int64] = []
        for index in int64(0)..count:
            stream.reset()
            let started = time.monotonic()
            total += taken(stream, production, method, reals, trials)
            spent.append(started.elapsed().nanoseconds())
        spent.sort()
        let p50 = spent.get(count // 2)
        let p99 = spent.get(count * 99 // 100)
        let p999 = spent.get(count * 999 // 1000)
        print(`{p50} {p99} {p999} {spent.get(count - 1)} {total}`)
