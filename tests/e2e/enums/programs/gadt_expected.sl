# The type that is expected reaches the arms of a match in any place. For docs/examples/03-advanced/15h-gadts.sl.

enum Expr[T]:
    Num { value: int64 } -> Expr[int64]
    Flag { value: bool } -> Expr[bool]
    Many { items: list[Expr[T]] } -> Expr[list[T]]
    Other { value: T }

record Box[T]:
    held: T

enum Maybe[T]:
    Has { held: T }
    Nil

class Cell[T]:
    held: T

    fn new(self, held: T):
        self.held = held

    fn put(self, held: T) -> None:
        self.held := held

fn is_last[T](value: T, other: T) -> bool:
    return `{value}` == `{other}`

fn same[T](value: T) -> T:
    return value

fn both[T](value: T, other: T) -> tuple[T, T]:
    return (value, other)

fn read[T](expr: Expr[T], spare: T, again: bool) -> T:
    let one: T = again ? match expr:
        Num { value } => value + 1
        Flag { value } => not value
        _ => spare
    : spare
    return one

fn places[T](expr: Expr[T], spare: T) -> string:
    let in_list: list[T] = [spare, match expr:
        Num { value } => value + 1
        Flag { value } => not value
        _ => spare
    ]
    let in_map: map[string, T] = {'k': match expr:
        Num { value } => value + 2
        Flag { value } => value
        _ => spare
    }
    let in_tuple: tuple[T, bool] = (match expr:
        Num { value } => value + 3
        Flag { value } => value
        _ => spare
    , true)
    let in_record = Box[T] { held: match expr:
        Num { value } => value + 4
        Flag { value } => value
        _ => spare
    }
    let in_open: Box[T] = Box { held: match expr:
        Num { value } => value + 4
        Flag { value } => value
        _ => spare
    }
    let in_variant: Maybe[T] = Maybe.Has { held: match expr:
        Num { value } => value + 5
        Flag { value } => value
        _ => spare
    }
    let in_option: Option[T] = match expr:
        Num { value } => value + 6
        Flag { value } => value
        _ => None
    let cell = Cell(spare)
    cell.put(match expr:
        Num { value } => value + 8
        Flag { value } => value
        _ => spare
    )
    cell.held := match expr:
        Num { value } => value + cell_value(cell.held)
        Flag { value } => value
        _ => cell.held
    let given = is_last(spare, match expr:
        Num { value } => value
        Flag { value } => value
        _ => spare
    )
    let written = same[T](match expr:
        Num { value } => value + 9
        Flag { value } => value
        _ => spare
    )
    let returned: T = same(match expr:
        Num { value } => value + 10
        Flag { value } => value
        _ => spare
    )
    let pair: tuple[T, T] = both(match expr:
        Num { value } => value + 11
        Flag { value } => value
        _ => spare
    , spare)
    return `{in_list} {in_map} {in_tuple} {in_record} {in_open} {in_variant} {in_option} {cell.held} {given} {written} {returned} {pair}`

fn cell_value(value: int64) -> int64:
    return value * 100

fn main() -> None:
    print(read(Expr.Num { value: 1 }, int64(5), true))
    print(read(Expr.Flag { value: true }, true, true))
    print(places(Expr.Num { value: 1 }, int64(5)))
    print(places(Expr.Flag { value: true }, false))
    print(places(Expr.Many { items: [Expr.Other { value: 'x' }] }, ['y']))
