# Match a union by member type, test members with `is`, and narrow local names

record Point:
    x: int32
    label: string


class Sensor:
    pub id: int32

    fn new(id: int32):
        self.id = id


fn describe(value: Union[int32, string, Point, list[string], Sensor]) -> string:
    return match value:
        0 => 'zero'
        n: int32 if n < 0 => `negative {n}`
        n: int32 => `int {n}`
        '' => 'empty text'
        s: string => `text {s}`
        Point { x: 0, label } => `origin {label}`
        p: Point => `point {p.x}`
        [first, ...rest] => `list from {first}, {len(rest)} more`
        _: list[string] => 'empty list'
        sensor: Sensor => `sensor {sensor.id}`


fn size(value: Union[int32, string, list[string]]) -> int64:
    if value is int32:
        return 0
    if value is string:
        return len(value)
    return len(value)


fn present(value: Option[Union[int64, string]]) -> string:
    return match value:
        None => 'nothing'
        n: int64 => `number {n}`
        s: string => `text {s}`


# Two classes with one base and one protocol: a union of them converts to either.
protocol Named:
    fn name(self) -> string


class Animal:
    pub tag: string

    fn new(tag: string):
        self.tag = tag

    fn name(self) -> string:
        return self.tag


class Cat(Animal):
    fn new(tag: string):
        super(tag)


class Dog(Animal):
    fn new(tag: string):
        super(tag)

    override fn name(self) -> string:
        return `dog {self.tag}`


fn find(tag: string) -> Union[Cat, Dog]:
    return tag == 'tom' ? Cat(tag) : Dog(tag)


fn greet(who: Named) -> string:
    return `hello {who.name()}`


fn main() -> None:
    print(describe(0))
    print(describe(-4))
    print(describe(7))
    print(describe(''))
    print(describe('hi'))
    print(describe(Point { x: 0, label: 'home' }))
    print(describe(Point { x: 3, label: 'far' }))
    print(describe(['a', 'b', 'c']))
    let empty: list[string] = []
    print(describe(empty))
    print(describe(Sensor(9)))

    print(size(5))
    print(size('four'))
    print(size(['x', 'y']))

    let missing: Option[Union[int64, string]] = None
    let count: Option[Union[int64, string]] = 12
    print(present(missing))
    print(present(count))
    print(present('done'))

    let reading: Union[int32, string] = 'warm'
    if reading is not string:
        print(reading + 1)
    else:
        print(`{reading}!`)
    print(reading is string and len(reading) == 4)

    # Branches of different types make a union, as the arms of a match do.
    let limit = size('four') > 3 ? 'long' : 0
    print(limit is string)

    let found = find('rex')
    let pet: Animal = found
    print(pet.name())
    print(greet(found))
    print(greet(find('tom')))
