# An arm that performs an effect inside a junction, under an equality. For docs/examples/03-advanced/15h-gadts.sl.

effect Ask:
    fn get(n: int32) -> int32:
        ...

enum O[T]:
    A { v: int32 } -> O[int32]
    L { items: list[T] } -> O[list[T]]
    B

fn some_of[T](e: O[T], x: T) -> bool & {Ask}:
    return any(1, match e:
        A { v } => v + perform Ask.get(x)
        L { items } => int32(len([...items, ...x])) + perform Ask.get(2)
        B => 0
    ) == 13

fn all_of[T](e: O[T], x: T) -> T & {Ask}:
    return match e:
        A { v } if any(perform Ask.get(1), x) == v => v
        L { items: [first, ..._] } if all(perform Ask.get(1), perform Ask.get(2)) > 5 => [first, first]
        _ => x

fn both() -> None & {Ask}:
    print(some_of(O.A { v: 3 }, 1))
    print(some_of(O.A { v: 4 }, 1))
    print(some_of(O.L { items: ['a'] }, ['b', 'c']))
    print(some_of(O[bool].B, true))
    print(all_of(O.A { v: 10 }, 7))
    print(all_of(O.A { v: 11 }, 7))
    print(all_of(O.L { items: ['a'] }, ['b']))
    print(all_of(O.L { items: [] }, ['b']))
    print(all_of(O[bool].B, true))

fn main() -> None:
    handle both():
        effect Ask.get(n):
            return resume n * 10
