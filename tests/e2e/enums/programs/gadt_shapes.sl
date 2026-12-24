# Result types with variables inside other types. For docs/examples/03-advanced/15h-gadts.sl.

enum Shape[T]:
    One { value: int64 } -> Shape[int64]
    Text { text: string } -> Shape[string]
    Many { items: list[Shape[T]] } -> Shape[list[T]]
    Maybe { held: Option[T] } -> Shape[Option[T]]
    Table { keys: list[T], held: T } -> Shape[map[T, int64]]
    Both { left: Shape[T], right: T } -> Shape[tuple[T, T]]

pure fn build[T](shape: Shape[T]) -> T:
    return match shape:
        One { value } => value
        Text { text } => text
        Many { items } => build_all(items)
        Maybe { held } => held
        Table { keys, held } => {held: 1}
        Both { left, right } => (build(left), right)

pure fn build_all[T](items: list[Shape[T]]) -> list[T]:
    let built: list[T] = []
    for item in items:
        built.append(build(item))
    return built

enum Swap[A, B]:
    Keep { a: A, b: B }
    Turn { inner: Swap[A, B] } -> Swap[B, A]
    Same { value: A } -> Swap[A, A]

fn first[A, B](pair: Swap[A, B]) -> A:
    return match pair:
        Keep { a } => a
        Turn { inner } => second(inner)
        Same { value } => value

fn second[A, B](pair: Swap[A, B]) -> B:
    return match pair:
        Keep { b } => b
        Turn { inner } => first(inner)
        Same { value } => value

# The proof that two types are one.
enum Equal[A, B]:
    Proof -> Equal[A, A]

fn cast[A, B](proof: Equal[A, B], value: A) -> B:
    return match proof:
        Proof => value

fn all_of[A, B](proof: Equal[A, B], left: list[A], right: list[B]) -> list[B]:
    return match proof:
        Proof => [...left, ...right]

fn count[T](shape: Shape[T], value: T) -> int64:
    return match shape:
        Many { items } => len(value) + len(items)
        Maybe => value is None ? 0 : 1
        Both => 2
        _ => 100

fn before[T](pair: tuple[T, Shape[T]]) -> string:
    return match pair:
        (5, One { value }) => `five {value}`
        ('a', Text { text }) => `a {text}`
        ([], Many) => 'empty'
        ([x, ..._], Many { items }) => `first of {len(items)} {len([x, x])}`
        _ => 'other'

fn main() -> None:
    let nested: Shape[list[list[int64]]] = Shape.Many {
        items: [Shape.Many { items: [Shape.One { value: 1 }, Shape.One { value: 2 }] }, Shape.Many { items: [] }],
    }
    print(build(nested))
    print(nested)
    print(build(Shape.Maybe { held: 'x' }))
    print(build(Shape.Table { keys: ['k'], held: 'k' }))
    print(build(Shape.Both { left: Shape.Text { text: 'a' }, right: 'b' }))
    let pair = Swap.Turn { inner: Swap.Keep { a: 'left', b: 2 } }
    print(first(pair))
    print(second(pair))
    print(first(Swap.Same { value: [1, 2] }))
    let proof: Equal[string, string] = Equal.Proof
    print(cast(proof, 'same'))
    print(all_of(proof, ['a'], ['b']))
    print(count(nested, [[int64(1)], []]))
    print(count(Shape.One { value: 1 }, int64(1)))
    print(before((int64(5), Shape.One { value: 9 })))
    print(before(('a', Shape.Text { text: 't' })))
    let empty: list[int64] = []
    let many: Shape[list[int64]] = Shape.Many { items: [Shape.One { value: 1 }] }
    print(before((empty, many)))
    print(before(([int64(3)], many)))
