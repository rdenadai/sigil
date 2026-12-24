# The expected type under try, handle, fields and lambdas. For docs/examples/03-advanced/15h-gadts.sl.

effect Log:
    fn note(text: string) -> int32:
        ...
enum O[T]:
    A { v: int32 } -> O[int32]
    L { items: list[T] } -> O[list[T]]
    B
fn rr[T](x: T) -> Result[T, string]:
    return Ok(x)
class Box[T]:
    held: T
    fn new(self, held: T):
        self.held = held

fn tried[T](e: O[T], x: T) -> Result[T, string]:
    let a: T = try (match e:
        A { v } => rr(v + 1)
        L { items } => Ok([...items, ...x])
        B => rr(x)
    )
    let c: list[T] = [a, try (match e:
        A { v } => Ok(v + 2)
        _ => Ok(x)
    )]
    print(c)
    let box = Box(x)
    box.held := try (match e:
        A { v } => Ok(v + 3)
        _ => Ok(x)
    )
    print(box.held)
    box.held := match e:
        A { v } => v + 4
        _ => x
    print(box.held)
    return Ok(try (match e:
        A { v } => rr(v + 5)
        _ => Ok(x)
    ))

fn handled[T](e: O[T], x: T) -> T:
    let s: T = handle (match e:
        A { v } => v + perform Log.note('a')
        _ => x
    ):
        effect Log.note(text):
            return resume 10
    let f: Callable[T, T] = lambda y => match e:
        A { v } => v + y
        _ => y
    return f(s)

fn fails[T](e: O[T]) -> Result[int32, string]:
    let a = try (match e:
        A { v } => rr(v)
        L => rr(3)
        _ => rr(int32(4))
    )
    return Ok(a)

class Kept:
    chosen: Option[int32] = 5

    fn choose[T](self, e: O[T]) -> Option[int32]:
        self.chosen := match e:
            A => None
            _ => 3
        return self.chosen

fn main() -> None:
    let kept = Kept()
    print(kept.choose(O.A { v: 1 }))
    print(kept.choose(O[string].B))
    print(tried(O.A { v: 1 }, 9))
    print(tried(O.L { items: ['a'] }, ['b']))
    print(handled(O.A { v: 1 }, 9))
    print(handled(O[string].B, 'q'))
    print(fails(O.A { v: 1 }))
    print(fails(O[string].B))
