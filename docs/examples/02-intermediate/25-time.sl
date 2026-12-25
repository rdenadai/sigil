# Durations, a clock to measure with, and the clock of the system

import std.chrono.time as time
from std.chrono.time import Duration, Timestamp

# A function that needs the date takes it as a parameter, so a test can choose one.
fn expired(created: Timestamp, now: Timestamp) -> bool:
    return now.since(created) > time.hours(24)

# Twice the pause after each failure, and never more than the limit.
fn pause(failures: int32, limit: Duration) -> Duration:
    let length = time.milliseconds(100)
    for _ in 0..failures:
        length := length.times(2)
    return length < limit ? length : limit

async fn main() -> None:
    # Each function names its unit, and the methods read the duration in any unit.
    let film = time.hours(1) + time.minutes(42.5)
    print(film)
    print(film.minutes())
    print(time.seconds(1) - time.milliseconds(1250))

    for failures in 0..4:
        print(pause(failures, time.seconds(0.5)))

    # The key of a map
    let names = {time.seconds(60): 'a minute'}
    print(names.get(time.minutes(1), 'unknown'))

    # `monotonic` only moves forward: use it to measure.
    let start = time.monotonic()
    await time.sleep(time.milliseconds(5))
    print(start.elapsed() >= time.milliseconds(5))

    # `now` is the date in UTC. `since_epoch` gives the number to store, and `at` reads it.
    let created = time.at(time.nanoseconds(1766534400000000000))
    print(created.since_epoch())
    print(expired(created, created.plus(time.hours(23))))
    print(expired(created, created.plus(time.hours(25))))
    print(time.now() > created.plus(-time.hours(1)))
