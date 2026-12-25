module std.chrono.time

from std.numbers.math import round, trunc

const SECOND: int64 = 1000000000

# A length of time in whole nanoseconds. It can be negative.
@derive(Equatable, Hashable, Comparable, Addable, Subtractable, Negatable, Cloneable)
export class Duration:
    # `sleep` reads this field from C, so it stays the only one: see src/runtime/std/files/io.c.
    count: int64

    fn new(count: int64):
        self.count = count

    pub static fn default() -> Duration:
        return Duration(0)

    pub fn times(self, count: int64) -> Duration:
        return Duration(self.count * count)

    pub fn hours(self) -> float64:
        return self.count / (3600 * SECOND)

    pub fn minutes(self) -> float64:
        return self.count / (60 * SECOND)

    pub fn seconds(self) -> float64:
        return self.count / SECOND

    pub fn milliseconds(self) -> float64:
        return self.count / 1000000

    pub fn microseconds(self) -> float64:
        return self.count / 1000

    pub fn nanoseconds(self) -> int64:
        return self.count

    # Every digit in the largest unit that gives at least 1, up to seconds: `90s`, `1.5s`, `-250ms`.
    pub fn to_string(self) -> string:
        if reaches(self.count, SECOND):
            return `{decimal(self.count, SECOND, 9)}s`
        if reaches(self.count, 1000000):
            return `{decimal(self.count, 1000000, 6)}ms`
        if reaches(self.count, 1000):
            return `{decimal(self.count, 1000, 3)}us`
        return `{self.count}ns`

export fn hours(count: float64) -> Duration:
    return Duration(rounded(count, 3600 * SECOND))

export fn minutes(count: float64) -> Duration:
    return Duration(rounded(count, 60 * SECOND))

export fn seconds(count: float64) -> Duration:
    return Duration(rounded(count, SECOND))

export fn milliseconds(count: float64) -> Duration:
    return Duration(rounded(count, 1000000))

export fn microseconds(count: float64) -> Duration:
    return Duration(rounded(count, 1000))

export fn nanoseconds(count: int64) -> Duration:
    return Duration(count)

# A moment of the clock that only moves forward. It measures time and has no date.
@derive(Equatable, Hashable, Comparable, Cloneable)
export class Instant:
    count: int64

    fn new(count: int64):
        self.count = count

    pub fn elapsed(self) -> Duration:
        return monotonic().since(self)

    pub fn since(self, earlier: Instant) -> Duration:
        return Duration(self.count - earlier.count)

    pub fn plus(self, duration: Duration) -> Instant:
        return Instant(self.count + duration.nanoseconds())

export fn monotonic() -> Instant:
    return Instant(clock_monotonic())

# A moment of the clock of the system, in UTC. Someone can set that clock, also backwards.
@derive(Equatable, Hashable, Comparable, Cloneable)
export class Timestamp:
    count: int64

    fn new(count: int64):
        self.count = count

    pub fn since(self, earlier: Timestamp) -> Duration:
        return Duration(self.count - earlier.count)

    pub fn since_epoch(self) -> Duration:
        return Duration(self.count)

    pub fn plus(self, duration: Duration) -> Timestamp:
        return Timestamp(self.count + duration.nanoseconds())

export fn now() -> Timestamp:
    return Timestamp(clock_system())

export fn at(since_epoch: Duration) -> Timestamp:
    return Timestamp(since_epoch.nanoseconds())

export record TimeoutError:
    message: string

# The result of the work, or an error when the limit comes first. The work is then cancelled, and has stopped.
export async fn timeout[T](work: Task[T], limit: Duration) -> Result[T, TimeoutError]:
    if ended_within(work, limit):
        return Ok(await work)
    return Err(TimeoutError { message: `no result after {limit}` })

# The whole part apart from the rest, because the product of a large count has more digits than a float64.
fn rounded(count: float64, size: int64) -> int64:
    let whole = trunc(count)
    return int64(whole) * size + int64(round((count - whole) * float64(size)))

fn reaches(count: int64, size: int64) -> bool:
    return count >= size or count <= -size

fn decimal(count: int64, size: int64, digits: int64) -> string:
    # The remainder is never negative, so the quotient of a negative count is one too low.
    let whole = count // size
    let rest = count % size
    if count < 0 and rest > 0:
        whole += 1
        rest := size - rest
    if rest == 0:
        return string(whole)
    let places = digits
    loop rest % 10 == 0:
        rest := rest // 10
        places -= 1
    let fraction = string(rest)
    loop fraction.len() < places:
        fraction := `0{fraction}`
    return `{whole}.{fraction}`
