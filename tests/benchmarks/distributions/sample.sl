# Draw many values for check.py. Arguments: method, count, seed, trials, and the float parameters.
# Prints one value or error reason for each call, and then the raw words that all calls took and the most that one did.

import std.system.env as env
from dispatch import Value, call
from errors import DistributionError
from stream import Stream, seeded

fn text_of(value: Value) -> string:
    return value.whole ? string(value.integer) : string(value.real)

fn drawn(stream: Stream, method: string, reals: list[float64], trials: int64) -> string:
    return match call(stream, method, reals, trials):
        Ok(value) => text_of(value)
        Err(error) => `{error.reason}`

fn main() -> None:
    let arguments = env.args()
    let method = arguments.get(0)
    let count = int64(arguments.get(1))
    let stream = seeded(int64(arguments.get(2)))
    let trials = int64(arguments.get(3))
    let reals: list[float64] = []
    for place in int64(4)..arguments.len():
        reals.append(float64(arguments.get(place)))
    let total: int64 = 0
    let most: int64 = 0
    for index in int64(0)..count:
        stream.reset()
        print(drawn(stream, method, reals, trials))
        total += stream.count
        most := max(most, stream.count)
    print(`# {total} {most}`)
