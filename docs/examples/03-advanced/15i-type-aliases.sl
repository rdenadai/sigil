# A type alias is a second name for a type. Both names are the same type everywhere.

record Point:
    x: int32
    y: int32

# A long type, written once. An alias can name a type that is declared later.
type Shape = Union[Point, Circle, list[Point]]
type Corner = Point
type Pairs = list[tuple[string, int32]]
type Test = Callable[Shape, bool]

record Circle:
    center: Point
    radius: int32

# An alias of another alias, in a larger union
type Drawing = Union[Shape, string]

# A refinement type can have an alias as its base.
type Count = int32
type Positive = Count where value > 0

fn describe(shape: Shape) -> string:
    return match shape:
        Corner { x, y } => `point {x} {y}`
        c: Circle => `circle {c.radius}`
        [_, ...rest] => `path of {1 + len(rest)}`
        _: list[Point] => 'empty path'

fn is_round(shape: Shape) -> bool:
    return shape is Circle

fn count(shapes: list[Shape], test: Test) -> Count:
    let total: Count = 0
    for shape in shapes:
        if test(shape):
            total += 1
    return total

fn show(drawing: Drawing) -> string:
    # An alias of a union selects all of its members.
    return match drawing:
        shape: Shape => describe(shape)
        text: string => `text {text}`

fn main() -> None:
    # A value made with one name has the type of the other.
    let corner = Corner { x: 1, y: 2 }
    let point: Point = corner
    let round = Circle { center: point, radius: 3 }
    print(describe(corner))
    print(describe([point, corner]))
    print(count([corner, round], is_round))
    print(show(round))
    print(show('hello'))

    let pairs: Pairs = [('a', 1)]
    pairs.append(('b', 2))
    print(pairs)
    print(Positive(Count(4)))
