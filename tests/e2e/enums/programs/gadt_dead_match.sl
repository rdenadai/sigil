# A match without an arm for a type argument, in code with effects. For docs/examples/03-advanced/15h-gadts.sl.

effect Ask:
    fn get(n: int32) -> int32:
        ...

enum O[T]:
    One -> O[int32]
    Two { n: int32 } -> O[int32]

fn value[T](e: O[T]) -> None & {Ask}:
    let s = match e:
        One => perform Ask.get(3)
        Two { n } => n
    print(s)

fn given[T](e: O[T], spare: T) -> T & {Ask}:
    let first = perform Ask.get(1)
    print(first)
    return match e:
        One => perform Ask.get(4)
        Two { n } if perform Ask.get(5) > 100 => n
        Two { n } => n + spare

fn statement[T](e: O[T]) -> int32 & {Ask}:
    match e:
        One => print(perform Ask.get(6))
        Two { n } => print(n)
    return perform Ask.get(7)

fn all_of[T](items: list[O[T]], spare: T) -> None & {Ask}:
    for item in items:
        value(item)
        print(given(item, spare))
        print(statement(item))
    print('end')

fn both() -> None & {Ask}:
    let empty: list[O[string]] = []
    all_of(empty, 'x')
    all_of([O.One, O.Two { n: 2 }], 1)

fn main() -> None:
    handle both():
        effect Ask.get(n):
            return resume n * 10
