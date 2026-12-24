# Enums: a value is exactly one of the declared variants.
# Guide: docs/lang/03-advanced/08-enums.md

enum Color:
    Red
    Green
    Blue

enum Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 = 1.0 }
    Empty

# An enum can contain itself, so it describes trees.
enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

enum Expr:
    Num { value: int32 }
    Neg { inner: Expr }
    Add { left: Expr, right: Expr }

# No final `_`: the compiler checks that each variant has an arm.
fn area(shape: Shape) -> float64:
    return match shape:
        Circle { radius } => 3.0 * radius * radius
        Rect { width, height } => width * height
        Empty => 0.0

fn describe(shape: Shape) -> string:
    return match shape:
        Rect { width, height } if width == height => `a square of {width}`
        Circle { radius: 1.0 } => 'the unit circle'
        Shape.Empty => 'nothing'
        Circle or Rect => 'some shape'

# Together, the last two arms cover every `Err`.
enum Problem:
    Unknown { word: string }
    Negative

fn parse(word: string) -> Result[Shape, Problem]:
    return match word:
        'dot' => Ok(Shape.Empty)
        'hole' => Err(Problem.Negative)
        _ => Err(Problem.Unknown { word: word })

fn report(result: Result[Shape, Problem]) -> string:
    return match result:
        Ok(shape) => describe(shape)
        Err(Unknown { word }) => `what is a {word}?`
        Err(Negative) => 'less than nothing'

fn insert(tree: Tree[int32], value: int32) -> Tree[int32]:
    return match tree:
        Leaf => Tree.Node { left: Tree.Leaf, value: value, right: Tree.Leaf }
        Node { left, value: here, right } if value < here => Tree.Node {
            left: insert(left, value),
            value: here,
            right: right,
        }
        Node { left, value: here, right } => Tree.Node { left: left, value: here, right: insert(right, value) }

fn in_order[T](tree: Tree[T]) -> list[T]:
    return match tree:
        Leaf => []
        Node { left, value, right } => [...in_order(left), value, ...in_order(right)]

# Patterns can look inside the fields.
fn simplify(expr: Expr) -> Expr:
    return match expr:
        Neg { inner: Neg { inner } } => simplify(inner)
        Add { left: Num { value: 0 }, right } => simplify(right)
        other => other

fn main() -> None:
    let shapes = [Shape.Circle { radius: 2.0 }, Shape.Rect { width: 1.0 }, Shape.Empty]
    print(shapes)
    for shape in shapes:
        print(`{describe(shape)}: {area(shape)}`)

    for word in ['dot', 'blob', 'hole']:
        print(report(parse(word)))

    # Equality compares the variant, then the fields, so an enum can be a map key.
    let stock: map[Color, int32] = {Color.Red: 3, Color.Blue: 1}
    print(stock.get(Color.Red, 0))
    print(stock.get(Color.Green, 0))
    print(Shape.Rect { width: 2.0 } == Shape.Rect { width: 2.0, height: 1.0 })

    let tree: Tree[int32] = Tree.Leaf
    for value in [5, 2, 8, 1]:
        tree := insert(tree, value)
    print(in_order(tree))

    let zero = Expr.Num { value: 0 }
    let seven = Expr.Num { value: 7 }
    print(simplify(Expr.Add { left: zero, right: Expr.Neg { inner: Expr.Neg { inner: seven } } }))
