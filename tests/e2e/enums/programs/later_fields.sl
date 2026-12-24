# The default of a field can use fields that are declared after it.
enum Tree:
    Pair { left: Tree = Tree.Leaf { size: 1, name: 'left' }, right: Tree = Tree.Empty }
    Many { items: list[Tree] = [Tree.Many { items: [], count: 7 }], count: int32 = 2 }
    Leaf { size: int32, name: string }
    Empty

enum Choice:
    First { size: int32 = match Choice.Second { size: 4 }:
        Choice.Second { size } => size
        _ => 0
    }
    Second { size: int32 }

record Own:
    first: int32 = Own { first: 1, last: 5 }.last
    last: int32

record Left:
    first: int32 = Right { first: 1, last: 6 }.last
    last: int32

record Right:
    first: int32 = Left { first: 1, last: 7 }.last
    last: int32

fn main() -> None:
    print(Tree.Pair {})
    print(Tree.Many {})
    print(Choice.First {})
    print(Own { last: 9 })
    print([(Left { last: 9 }, Right { last: 9 })])
