# The numbers of `decide` and `center` are the ones of scikit-fuzzy 0.5.0, with `defuzz(..., 'centroid')`.
import std.numbers.fuzzy as fuzzy

record Room:
    heat: float64
    wet: float64

fn is_close(found: Option[float64], wanted: float64) -> bool:
    return match found:
        value: float64 => abs(value - wanted) < 1e-9
        None => false

fn check(one: fuzzy.Curve, values: list[float64], wanted: list[float64]) -> None:
    for index in 0..values.len():
        assert_eq(one.at(values.get(index)), wanted.get(index))

fn fan(steps: int64 = 200) -> fuzzy.Controller[Room]:
    let warm = fuzzy.rises(20, 30)
    let damp = fuzzy.triangle(40, 70, 100)
    let made = fuzzy.Controller[Room](0, 100, steps)
    made.rule(lambda room => fuzzy.both(warm.at(room.heat), damp.at(room.wet)), fuzzy.rises(50, 100))
    made.rule(lambda room => fuzzy.opposite(warm.at(room.heat)), fuzzy.falls(0, 50))
    return made

test 'slopes':
    let values: list[float64] = [-1e300, 20, 22.5, 30, 1e300]
    check(fuzzy.rises(20, 30), values, [0, 0, 0.25, 1, 1])
    check(fuzzy.falls(20, 30), values, [1, 1, 0.75, 0, 0])

test 'trapezoid and triangle':
    check(fuzzy.trapezoid(10, 20, 30, 40), [9, 10, 15, 20, 30, 35, 41], [0, 0, 0.5, 1, 1, 0.5, 0])
    check(fuzzy.triangle(40, 70, 100), [40, 55, 70, 85, 100], [0, 0.5, 1, 0.5, 0])

test 'a side can be a wall':
    check(fuzzy.triangle(0, 0, 10), [-0.1, 0, 5], [0, 1, 0.5])
    check(fuzzy.triangle(0, 10, 10), [5, 10, 10.1], [0.5, 1, 0])

test 'bell':
    let bell = fuzzy.bell(4, 1.5)
    assert_eq(bell.at(4), 1.0)
    assert(is_close(bell.at(1), 0.1353352832366127))
    assert(is_close(bell.at(2), 0.41111229050718745))
    assert_eq(bell.at(1), bell.at(7))

test 'a matrix keeps its shape':
    let half = fuzzy.rises(0, 2)
    assert_eq(half.over(m![[0.0, 1.0], [2.0, 3.0]]), m![[0.0, 0.5], [1.0, 1.0]])
    assert_eq(half.over(m![[0.0, 1.0], [2.0, 3.0]].transpose()), m![[0.0, 1.0], [0.5, 1.0]])

test 'combining':
    assert_eq(fuzzy.both(0.25, 0.75), 0.25)
    assert_eq(fuzzy.either(0.25, 0.75), 0.75)
    assert_eq(fuzzy.opposite(0.25), 0.75)

test 'center':
    assert(is_close(fuzzy.center([0, 1, 3, 4], [0, 1, 0.5, 0.25]), 1.8771929824561402))
    assert_eq(fuzzy.center([2, 4], [1, 1]), 3.0)
    assert_eq(fuzzy.center([2, 4], [0, 0]), None)
    assert_eq(fuzzy.center([2], [1]), None)
    assert_eq(fuzzy.center([], []), None)

test 'decide':
    let one = fan()
    assert(is_close(one.decide(Room { heat: 28, wet: 65 }), 66.36363636363643))
    assert(is_close(one.decide(Room { heat: 25, wet: 55 }), 50.0))
    assert(is_close(one.decide(Room { heat: 21, wet: 90 }), 26.384180790960393))
    assert(is_close(one.decide(Room { heat: 35, wet: 70 }), 83.33333333333336))
    assert(is_close(one.decide(Room { heat: 20, wet: 65 }), 16.66666666666667))

test 'nothing applies':
    assert_eq(fan().decide(Room { heat: 35, wet: 10 }), None)
    assert_eq(fuzzy.Controller[Room](0, 1).decide(Room { heat: 0, wet: 0 }), None)

test 'the inputs can be a list':
    let one = fuzzy.Controller[list[float64]](-10, 10, steps=2)
    one.rule(lambda now => now.get(0), fuzzy.triangle(-10, 0, 10))
    assert(is_close(one.decide([0.5]), 0.0))
