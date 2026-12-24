# Bounds, classes, effects and generic calls with a part of a type. For docs/examples/03-advanced/15h-gadts.sl.

enum Crew[T: Comparable]:
    Alone { member: T }
    Led { by: T, over: T } -> Crew[tuple[T, T]]
    Sub { inner: Crew[T] } -> Crew[tuple[T, T]]

fn least[N: Comparable](first: N, second: N) -> N:
    return first < second ? first : second

fn names[T: Comparable](crew: Crew[T]) -> string:
    return match crew:
        Alone { member } => `{member}`
        Led { by, over } => `{by < over} {least(over, by)} {least((by, over), (over, by))}`
        Sub { inner } => `sub {names(inner)}`

effect Log:
    fn note(text: string) -> int32:
        ...

enum Bag[T]:
    One { value: T }
    Many { items: list[T] } -> Bag[list[T]]
    Named { first: string, second: T } -> Bag[tuple[string, T]]
    Fails { error: string } -> Bag[Result[T, string]]
    Grid { cells: Matrix[float64] } -> Bag[Matrix[float64]]
    Point { x: int64, y: int64 } -> Bag[set[int64]]

fn double[X](x: X) -> list[X]:
    return [x, x]

fn noted[X](x: X, text: string) -> X & {Log}:
    let n = perform Log.note(`{text} {x}`)
    return x

fn describe[T](bag: Bag[T], spare: T) -> T & {Log}:
    return match bag:
        Many { items: [x, ...rest] } => [...double(noted(x, 'first')), ...rest, ...spare]
        Many => spare
        Named { first, second } => (noted(first, 'text'), noted(second, 'held'))
        Fails { error } => Err(noted(error, 'error'))
        Grid { cells } => cells + spare
        Point { x, y } => {x, y}
        One { value } => noted(value, 'one')

class Holder[T]:
    held: Bag[T]

    fn new(self, held: Bag[T]):
        self.held = held

    fn size(self) -> int64:
        return match self.held:
            Many { items } => len(double(items)) + len(items)
            Named { second } => len([second])
            _ => 0

    fn moved[U](self, bag: Bag[U], x: U) -> list[U]:
        return match bag:
            Many { items: [first, ..._] } => [x, [first]]
            Point { x: a } => [{a}]
            _ => [x]

fn later[T](bag: Bag[T], spare: T) -> T:
    fn inside() -> T:
        return match bag:
            Many { items } => [...items, ...spare]
            _ => spare
    let twice: T = match bag:
        Many { items } => grow(items, lambda item => [item, item])
        _ => spare
    print(twice)
    return inside()

fn grow[X](items: list[X], make: Callable[X, list[X]]) -> list[X]:
    let whole: list[X] = []
    for item in items:
        for each_one in make(item):
            whole.append(each_one)
    return whole

fn main() -> None:
    print(names(Crew.Alone { member: 'rex' }))
    print(names(Crew.Led { by: 'rex', over: 'max' }))
    let sub = Crew.Sub { inner: Crew.Led { by: 4, over: 3 } }
    print(names(sub))

    handle show_all():
        effect Log.note(text):
            print(`note {text}`)
            return resume 1

    let bag = Bag.Many { items: ['a', 'b'] }
    print(Holder(bag).size())
    print(Holder(bag).moved(Bag.Many { items: [int64(1)] }, [int64(2)]))
    print(Holder(bag).moved(Bag.Point { x: 5, y: 6 }, {int64(1)}))
    print(Holder(Bag.One { value: 1 }).size())
    print(later(bag, ['z']))
    print(later(Bag.One { value: 1.5 }, 2.5))
    print(bag)
    let unique: set[Bag[int64]] = {Bag.One { value: 4 }, Bag.One { value: 4 }}
    print(len(unique))

fn show_all() -> None & {Log}:
    print(describe(Bag.Many { items: ['a', 'b'] }, ['c']))
    print(describe(Bag.Many { items: [[1], [2, 3]] }, [[4]]))
    print(describe(Bag.Named { first: 'k', second: [1.5] }, ('', [0.5])))
    let failed: Bag[Result[int32, string]] = Bag.Fails { error: 'bad' }
    let good: Result[int32, string] = Ok(1)
    print(describe(failed, good))
    print(describe(Bag.Grid { cells: m![[1.0, 2.0], [3.0, 4.0]] }, m![[1.0, 0.0], [0.0, 1.0]]))
    print(describe(Bag.Point { x: 7, y: 8 }, {int64(1)}))
    print(describe(Bag.One { value: 'v' }, 'w'))
