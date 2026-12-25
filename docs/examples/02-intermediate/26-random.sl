# Random numbers that a seed repeats, and secure bytes from the system

import std.numbers.random as random
from std.numbers.random import RandomError, Rng

record Player:
    name: string
    strength: int64

# The same generator goes through the whole program, so one seed repeats everything.
fn create(rng: Rng, name: string) -> Player:
    return Player { name: name, strength: rng.int_between(3, 18) }

fn main() -> Result[None, RandomError]:
    let rng = random.seeded(42)

    # Both ends are included: this is a die.
    let rolls: list[int64] = []
    for _ in 0..8:
        rolls.append(rng.int_between(1, 6))
    print(rolls)

    # From 0 up to 1, without 1
    print(rng.float())
    print(rng.bool())

    print(create(rng, 'Ana'))

    let cards = ['ace', 'king', 'queen', 'jack', 'ten']
    print(rng.choice(cards))
    print(rng.sample(cards, 2))  # two different cards; the list stays as it is
    rng.shuffle(cards)  # changes the list
    print(cards)

    # The seed is all that a program stores to get the same values again.
    print(random.seeded(42).int_between(1, 6) == rolls.get(0))

    # Other values in each run
    let other = random.from_system()
    print(0.0 <= other.float() < 1.0)

    # For keys and tokens. An Rng is not for secrets: its values can be predicted.
    let key = try random.secure_bytes(16)
    print(key.len())
    match random.secure_bytes(-1):
        Err(error) => print(error.reason)
        _ => print('bytes')
    return Ok(None)
