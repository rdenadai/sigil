# std.numbers.fuzzy: sets with soft edges, and rules that give one number

import std.numbers.fuzzy as fuzzy

# What the rules look at
record Room:
    heat: float64
    wet: float64

fn main() -> None:
    let warm = fuzzy.rises(20, 30)
    let damp = fuzzy.triangle(40, 70, 100)
    print(warm.at(25))
    print(warm.over(m![15.0, 22.5, 40.0]))

    let slow = fuzzy.falls(0, 50)
    let fast = fuzzy.rises(50, 100)
    let fan = fuzzy.Controller[Room](low=0, high=100)
    fan.rule(lambda room => fuzzy.both(warm.at(room.heat), damp.at(room.wet)), fast)
    fan.rule(lambda room => fuzzy.opposite(warm.at(room.heat)), slow)

    for room in [Room { heat: 35, wet: 70 }, Room { heat: 28, wet: 65 }, Room { heat: 18, wet: 70 }]:
        match fan.decide(room):
            speed: float64 => print(speed.to_string(decimals=1))
            None => print('no rule applies')
    print(fan.decide(Room { heat: 35, wet: 10 }))
