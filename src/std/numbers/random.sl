module std.numbers.random

const LOW_HALF: int64 = 0xffffffff
const GOLDEN: int64 = -7046029254386353131  # 0x9e3779b97f4a7c15

# Why there are no secure bytes. `Unavailable`: the system refused.
export enum RandomReason:
    InvalidArgument
    Unavailable

export record RandomError:
    reason: RandomReason
    message: string

# xoshiro256** by David Blackman and Sebastiano Vigna. Programs store seeds, so the values that a seed gives never
# change. The property tests use the same generator: src/runtime/testing/choices.c.
export class Rng:
    first: int64
    second: int64
    third: int64
    fourth: int64

    fn new(first: int64, second: int64, third: int64, fourth: int64):
        self.first = first
        self.second = second
        self.third = third
        self.fourth = fourth

    # The next 64 bits
    fn draw(self) -> int64:
        let mixed = rotated(added(self.second, self.second << 2), 7)
        let shifted = self.second << 17
        self.third := self.third ^ self.first
        self.fourth := self.fourth ^ self.second
        self.second := self.second ^ self.third
        self.first := self.first ^ self.fourth
        self.third := self.third ^ shifted
        self.fourth := rotated(self.fourth, 45)
        return added(mixed, mixed << 3)

    # Both ends are included.
    pub fn int_between(self, low: int64, high: int64) -> int64:
        requires low <= high
        if low < 0 and high > low + 9223372036854775807:
            # At least half of all numbers are in the range.
            let number = self.draw()
            loop number < low or number > high:
                number := self.draw()
            return number
        # Take as many bits as the range needs, and draw again when they are over it: a remainder would favor the low
        # numbers.
        let last = high - low
        let mask = last
        mask := mask | (mask >> 1)
        mask := mask | (mask >> 2)
        mask := mask | (mask >> 4)
        mask := mask | (mask >> 8)
        mask := mask | (mask >> 16)
        mask := mask | (mask >> 32)
        let offset = self.draw() & mask
        loop offset > last:
            offset := self.draw() & mask
        return low + offset

    # From 0 up to 1, which it never is: the 53 bits that a float64 holds.
    pub fn float(self) -> float64:
        return float64(self.draw() >> 11) / 9007199254740992.0

    pub fn bool(self) -> bool:
        return self.draw() < 0

    pub fn choice[T](self, items: list[T]) -> T:
        requires items.len() > 0
        return items.get(self.int_between(0, items.len() - 1))

    # In place
    pub fn shuffle[T](self, items: list[T]) -> None:
        let last = items.len() - 1
        loop last > 0:
            swap(items, last, self.int_between(0, last))
            last -= 1

    # `count` different places of the list, in random order
    pub fn sample[T](self, items: list[T], count: int64) -> list[T]:
        requires 0 <= count <= items.len()
        let rest: list[T] = []
        for item in items:
            rest.append(item)
        let taken: list[T] = []
        for index in 0..count:
            swap(rest, index, self.int_between(index, rest.len() - 1))
            taken.append(rest.get(index))
        return taken

# The same seed gives the same values, on every machine and in every version.
export fn seeded(seed: int64) -> Rng:
    return Rng(mixed(seed, 1), mixed(seed, 2), mixed(seed, 3), mixed(seed, 4))

# A seed that nobody chose, from the system
export fn from_system() -> Rng:
    return seeded(system_seed())

fn swap[T](items: list[T], one: int64, other: int64) -> None:
    let kept = items.get(one)
    items.set(one, items.get(other))
    items.set(other, kept)

# Number `step` of SplitMix64
fn mixed(seed: int64, step: int64) -> int64:
    let state = added(seed, multiplied(GOLDEN, step))
    state := multiplied(state ^ (state >> 30), -4658895280553007687)  # 0xbf58476d1ce4e5b9
    state := multiplied(state ^ (state >> 27), -7723592293110705685)  # 0x94d049bb133111eb
    return state ^ (state >> 31)

fn rotated(value: int64, count: int64) -> int64:
    return (value << count) | (value >> (64 - count))

# The operators `+` and `*` stop the program when a result does not fit. The generator needs its lowest 64 bits.
fn added(a: int64, b: int64) -> int64:
    let low = (a & LOW_HALF) + (b & LOW_HALF)
    let high = (a >> 32) + (b >> 32) + (low >> 32)
    return (high << 32) | (low & LOW_HALF)

fn multiplied(a: int64, b: int64) -> int64:
    let result: int64 = 0
    for place in int64(0)..64:
        if (b >> place) & 1 == 1:
            result := added(result, a << place)
    return result
