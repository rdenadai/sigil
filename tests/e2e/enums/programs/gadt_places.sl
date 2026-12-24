# A match on a variant with a result type, in every place that can hold one. For docs/examples/03-advanced/15h-gadts.sl.

type Age = int32 where value >= 0

enum Expr[T]:
    Num { value: int64 } -> Expr[int64]
    Text { text: string } -> Expr[string]
    Old { age: Age } -> Expr[Age]
    Small { small: int32 } -> Expr[int32]
    Both { left: Expr[int64], right: Expr[string] } -> Expr[tuple[int64, string]]
    Nested { inner: Expr[Expr[string]] } -> Expr[Expr[string]]
    Same { inner: Expr[T] }

enum Pair[A, B]:
    Left { a: string, b: B } -> Pair[string, B]
    Right { a: A, b: bool } -> Pair[A, bool]

enum Shape[A, B]:
    Fixed { b: B } -> Shape[int64, B]
    Free { a: A, b: B }

enum Only[T]:
    One -> Only[int64]

class Tool:
    label: string

    fn new(self, label: string):
        self.label = label

    fn get[T](self, expr: Expr[T], extra: T) -> T:
        return match expr:
            Num { value } => value + extra
            Text { text } => `{self.label}{text}{extra}`
            Same { inner } => self.get(inner, extra)
            _ => extra

class Holder[T]:
    held: Expr[T]
    spare: T

    fn new(self, held: Expr[T], spare: T):
        self.held = held
        self.spare = spare

    fn value(self) -> T:
        return deep(self.held, self.spare)

    fn name(self) -> string:
        return match self.held:
            Num { value } => `num {value} {self.spare}`
            Text { text } => `text {text} {self.spare}`
            _ => 'other'

fn first[A, B](pair: tuple[A, B]) -> A:
    let (a, _) = pair
    return a

fn second[A, B](pair: tuple[A, B]) -> B:
    let (_, b) = pair
    return b

fn deep[T](expr: Expr[T], spare: T) -> T:
    fn twice(value: T) -> T:
        return match expr:
            Num => value + value
            Text => `{value}{value}`
            _ => value

    fn keep[U](value: U, again: T) -> tuple[U, T]:
        return (value, again)

    let join: Callable[T, T] = lambda value => twice(value)
    return match expr:
        Num { value } => join(value + spare)
        Text { text } => second(keep(1, join(text)))
        Same { inner } => deep(inner, spare)
        Both => (first(spare) + 1, `{second(spare)}?`)
        Old => 5
        _ => spare

fn half(value: int64) -> Result[int64, string]:
    return value % 2 == 0 ? Ok(value // 2) : Err(`{value} is odd`)

fn halved[T](expr: Expr[T], spare: T) -> Result[T, string]:
    return match expr:
        Num { value } => Ok(try half(value))
        Text { text } => Err(text)
        _ => Ok(spare)

fn chosen[T](subject: Union[Expr[T], string], spare: T) -> T:
    return match subject:
        Num { value } => value + spare
        Text { text } => `{text}{spare}`
        text: string => spare
        _ => spare

fn maybe[T](subject: Option[Expr[T]], items: list[T]) -> list[T]:
    return match subject:
        Num { value } => [value, 1, ...items]
        Same { inner: Text { text } } => [text, ...items]
        None => []
        _ => items

fn both[A, B](pair: Pair[A, B], a: A) -> string:
    return match pair:
        Left { a: held, b } => `{held}{a} {b}`
        Right { a: held, b } => `{held} {b}`

fn swapped[A, B](shape: Shape[A, B], b: B) -> A:
    return match shape:
        Fixed { b: held } if held == b => 1
        Fixed => 2
        Free { a } => a

fn listed[T](items: list[Expr[T]], spare: T) -> T:
    return match items:
        [Num { value }, ...rest] => value + listed(rest, spare)
        [Text { text }, ...rest] => `{text}{listed(rest, spare)}`
        [first, ...rest] => listed(rest, spare)
        _ => spare

fn grown[T, U](expr: Expr[T], part: U) -> string:
    return match expr:
        Num => grown(Expr.Text { text: 'a' }, part)
        Text { text } => `{text} {part}`
        _ => `{part}`

fn walk[T](expr: Expr[T], spare: T) -> Iterator[T]:
    yield match expr:
        Num { value } => value + spare
        Text { text } => `{text}{spare}`
        _ => spare
    yield spare

fn never[T](only: Only[T], spare: T) -> T:
    return match only:
        One => spare + 1

fn silent[T](only: Option[Only[T]]) -> string:
    match only:
        One => print('one')
        None => print('none')
    return 'done'

fn show_walk(expr: Expr[string]) -> Result[None, PipelineError]:
    for item in walk(expr, '#'):
        print(item)
    return Ok(None)

fn main() -> None:
    let num = Expr.Num { value: 4 }
    let text = Expr.Text { text: 'ab' }
    let both_kinds = Expr.Both { left: num, right: text }
    print(Tool('t').get(num, int64(2)))
    print(Tool('t').get(Expr.Same { inner: text }, '!'))
    print(Tool('t').get(both_kinds, (int64(1), 'x')))
    print(Holder(num, int64(3)).value())
    print(Holder(text, 's').value())
    print(Holder(text, 's').name())
    print(Holder(both_kinds, (int64(1), 'y')).value())
    print(deep(Expr.Old { age: 3 }, Age(4)))
    print(deep(Expr.Small { small: 3 }, 4))
    print(halved(num, int64(0)))
    print(halved(Expr.Num { value: 3 }, int64(0)))
    print(halved(text, ''))
    print(chosen(text, '+'))
    print(chosen('plain', int64(9)))
    print(maybe(num, [int64(7)]))
    print(maybe(Expr.Same { inner: text }, ['c']))
    print(both(Pair.Left { a: 'l', b: 3 }, 'm'))
    print(both(Pair.Right { a: 1, b: true }, 1))
    print(swapped(Shape.Fixed { b: 'k' }, 'k'))
    print(swapped(Shape.Fixed { b: 'k' }, 'j'))
    print(swapped(Shape.Free { a: 'free', b: 1 }, 2))
    print(listed([num, num], int64(1)))
    print(listed([text, text], '.'))
    print(grown(num, 1.5))
    let walked: Result[None, PipelineError] = show_walk(text)
    print(never(Only.One, int64(4)))
    print(silent(Only.One))
    let absent: Option[Only[string]] = None
    print(silent(absent))
