# An instrumented copy of the generator in src/std/numbers/random.sl, for this prototype only. It counts the raw
# words, records them and the branches taken when `tracing`, and can serve scripted words before the seeded ones.
# parity.sl compares it with the production generator.

const LOW_HALF: int64 = 0xffffffff
const GOLDEN: int64 = -7046029254386353131

export class Stream:
    first: int64
    second: int64
    third: int64
    fourth: int64
    script: list[int64]
    position: int64 = 0
    pub tracing: bool = false
    pub count: int64 = 0
    pub words: list[int64] = []
    pub trace: list[string] = []

    fn new(self, first: int64, second: int64, third: int64, fourth: int64, script: list[int64]):
        self.first = first
        self.second = second
        self.third = third
        self.fourth = fourth
        self.script = script

    # The next 64 bits: a scripted word while there are any, which leaves the generator where it is
    pub fn draw(self) -> int64:
        let word: int64 = 0
        if self.position < self.script.len():
            word := self.script.get(self.position)
            self.position += 1
        else:
            word := self.advance()
        self.count += 1
        if self.tracing:
            self.words.append(word)
        return word

    fn advance(self) -> int64:
        let mixed_word = rotated(added(self.second, self.second << 2), 7)
        let shifted = self.second << 17
        self.third := self.third ^ self.first
        self.fourth := self.fourth ^ self.second
        self.second := self.second ^ self.third
        self.first := self.first ^ self.fourth
        self.third := self.third ^ shifted
        self.fourth := rotated(self.fourth, 45)
        return added(mixed_word, mixed_word << 3)

    # The word that the next `draw` gives, without taking it
    pub fn peek(self) -> int64:
        if self.position < self.script.len():
            return self.script.get(self.position)
        let mixed_word = rotated(added(self.second, self.second << 2), 7)
        return added(mixed_word, mixed_word << 3)

    pub fn mark(self, tag: string) -> None:
        if self.tracing:
            self.trace.append(tag)

    # Forget what the last call took
    pub fn reset(self) -> None:
        self.count := 0
        if self.tracing:
            self.words := []
            self.trace := []

    pub fn float(self) -> float64:
        return float64(self.draw() >> 11) / 9007199254740992.0

    pub fn int_between(self, low: int64, high: int64) -> int64:
        requires low <= high
        if low < 0 and high > low + 9223372036854775807:
            let number = self.draw()
            loop number < low or number > high:
                number := self.draw()
            return number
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

export fn seeded(seed: int64, script: list[int64] = []) -> Stream:
    return Stream(mixed(seed, 1), mixed(seed, 2), mixed(seed, 3), mixed(seed, 4), script)

fn mixed(seed: int64, step: int64) -> int64:
    let state = added(seed, multiplied(GOLDEN, step))
    state := multiplied(state ^ (state >> 30), -4658895280553007687)
    state := multiplied(state ^ (state >> 27), -7723592293110705685)
    return state ^ (state >> 31)

fn rotated(value: int64, count: int64) -> int64:
    return (value << count) | (value >> (64 - count))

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
