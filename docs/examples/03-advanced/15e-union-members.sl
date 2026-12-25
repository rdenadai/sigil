# Unions whose members are records, tuples, options, and classes

record Point:
    x: int32
    label: string


record Shape:
    at: Union[int32, Point]
    tag: Union[string, tuple[int32, list[int32]]]


class Sensor:
    id: int32
    last: Union[bool, int32, string] = false

    fn new(id: int32):
        self.id = id


class Box[T]:
    pub items: list[T] = []


class Names(Box[string]):
    pub owner: string = 'Ana'


fn label(x: int32) -> Union[int32, string]:
    if x > 0:
        return `n{x}`
    return x


fn locate(x: int32) -> (Union[int32, Point]):
    if x > 0:
        return Point { x: x, label: `p{x}` }
    return x


fn main() -> None:
    # A union holds a record, a tuple, an option, or a class instance.
    let at: Union[int32, Point] = locate(2)
    let pair: Union[string, tuple[int32, string]] = (1, 'one')
    let maybe: Union[int32, Option[Point]] = None
    let sensor = Sensor(7)
    let reading: Union[string, Sensor] = sensor
    print(at == locate(2))

    # Unions compare by member: same member type and equal values.
    let places: set[Union[int32, Point]] = {at, locate(2), locate(-1)}
    print(len(places))
    let same: Union[string, Sensor] = sensor
    print(reading == same)

    # Record construction copies and freezes the active member.
    let values: list[int32] = [1, 2]
    let shape = Shape { at: at, tag: (3, values) }
    values.append(3)
    print(shape == Shape { at: locate(2), tag: (3, [1, 2]) })
    maybe := Point { x: 1, label: 'm' }
    print(maybe == maybe)

    # A union compares with a member value or a narrower union.
    let small = label(3)
    print(small == 'n3' and label(0) == 0)
    sensor.last := small
    print(sensor.last == small)

    # So does an option.
    let start: Option[Point] = Point { x: 1, label: 'p1' }
    print(start == Point { x: 1, label: 'p1' } and start != None)

    # A tuple of any length is a member too.
    let names: tuple[string, ...] = ('a', 'b')
    let found: Union[int32, tuple[string, ...]] = names
    if found is tuple[string, ...]:
        print(found)

    # A mixed literal infers one flat union.
    let mixed = [small, true, 4]
    print(4 in mixed)

    # An object of a subclass is stored as its base.
    let boxed: Union[Box[string], int32] = Names()
    print(boxed is Box[string])
