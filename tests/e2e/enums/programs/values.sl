enum Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 = 2.0 }
    Named { name: string, tags: list[string] }
    Empty

enum Color:
    Red
    Green
    Blue

record Pixel:
    color: Color
    at: tuple[int32, int32]

enum Expr:
    Num { value: int32 }
    Add { left: Expr, right: Expr }
    Neg { inner: Expr }
    Many { items: list[Expr] }
    Maybe { inner: Option[Expr] }
    Pair { both: tuple[Expr, Color] }
    Dot { pixel: Pixel }

class Holder:
    pub shape: Shape
    pub history: list[Shape] = []

    pub fn new(shape: Shape) -> None:
        self.shape = shape
        self.history := [shape]

    pub fn change(shape: Shape) -> None:
        self.shape := shape
        self.history.append(shape)

fn eval(expr: Expr) -> int32:
    return match expr:
        Num { value } => value
        Add { left, right } => eval(left) + eval(right)
        Neg { inner } => -eval(inner)
        Many { items } => total(items)
        Maybe { inner } => maybe(inner)
        Pair { both: (first, _) } => eval(first)
        Dot { pixel: Pixel { at: (x, _) } } => x

fn maybe(value: Option[Expr]) -> int32:
    return match value:
        None => 0
        e: Expr => eval(e)

fn total(items: list[Expr]) -> int32:
    let sum = 0
    for item in items:
        sum := sum + eval(item)
    return sum

fn name(color: Color) -> string:
    return match color:
        Red => 'red'
        Color.Green or Blue => 'other'

fn main() -> None:
    let n = Expr.Num { value: 3 }
    let e = Expr.Add { left: n, right: Expr.Neg { inner: Expr.Num { value: 1 } } }
    print(e)
    print(eval(e))
    let m = Expr.Many { items: [e, n, Expr.Maybe { inner: n }, Expr.Maybe { inner: None }] }
    print(m)
    print(eval(m))
    print(Expr.Pair { both: (n, Color.Blue) })
    print(Expr.Dot { pixel: Pixel { color: Color.Red, at: (4, 5) } })
    print(name(Color.Red))
    print(name(Color.Blue))
    let tags = ['a', 'b']
    let s = Shape.Named { name: `x{tags.len()}`, tags: tags }
    tags.append('c')
    print(s)
    let h = Holder(s)
    h.change(Shape.Rect { width: 1.0 })
    h.change(Shape.Empty)
    print(h.history)
    print(h.shape == Shape.Empty)
    print(h.history.get(1) == Shape.Rect { width: 1.0, height: 2.0 })
    print(h.history.get(1) != Shape.Rect { width: 1.0, height: 2.5 })
    let counts: map[Color, int32] = {Color.Red: 1, Color.Green: 2}
    counts.set(Color.Red, 7)
    print(counts)
    print(counts.get(Color.Red, 0))
    let colors = {Color.Red, Color.Blue, Color.Red}
    print(colors.len())
    print(Color.Blue in colors)
    print(string(Color.Red))
    print(`{e}`)
    let o: Option[Color] = Color.Red
    match o:
        None => print('none')
        Red => print('red!')
        _ => print('some')
    let u: Union[Color, int32] = Color.Green
    match u:
        n: int32 => print(n)
        Green => print('green')
        c: Color => print(c)
    e
    Shape.Circle { radius: 2.0 }
    let arr = ![Color.Red, Color.Blue]
    print(arr)
    let re = Shape.Circle { radius: 2.0 }
    re := Shape.Named { name: 'q', tags: [] }
    re := re
    print(re)
