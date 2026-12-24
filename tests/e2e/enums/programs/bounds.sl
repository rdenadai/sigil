enum Shape:
    Circle { radius: float64 }
    Empty

enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

fn show[T: Stringable](x: T) -> string:
    return x.to_string()

fn same[T](x: T, y: T) -> bool:
    return x == y

fn key[T](x: T) -> map[T, int32]:
    return {x: 1}

class Cell[T]:
    pub value: T

    pub fn new(value: T) -> None:
        self.value = value

    pub fn text() -> string:
        return `{self.value}`

class Sub(Cell[Shape]):
    pub fn new(value: Shape) -> None:
        super(value)

    pub fn swap(s: Shape) -> Shape:
        let old = self.value
        self.value := s
        return old

fn main() -> None:
    print(show(Shape.Empty))
    print(show(Shape.Circle { radius: 1.5 }))
    print(same(Shape.Empty, Shape.Circle { radius: 1.5 }))
    print(key(Shape.Circle { radius: 1.5 }))
    print(Shape.Empty.to_string())
    print(Cell(Shape.Empty).text())
    print(Cell(Tree.Node { left: Tree.Leaf, value: 'x', right: Tree.Leaf }).text())
    let s = Sub(Shape.Empty)
    print(s.swap(Shape.Circle { radius: 2.0 }))
    print(s.text())
    print(s.value)
    let l: list[Tree[complex]] = [Tree.Leaf, Tree.Node { left: Tree.Leaf, value: complex(1.0, 2.0), right: Tree.Leaf }]
    print(l)
