# A type parameter written in a pattern is the type that the arm knows.
enum Val[T]:
    Num { value: int32 } -> Val[int32]
    Text { text: string } -> Val[string]
    Less { inner: Val[T] }

fn shown[T](value: Val[T]) -> string:
    return match value:
        Num { value } => `{value}`
        Text { text } => text
        Less { inner } => `-{shown(inner)}`

fn pair[T](value: Val[T], other: Option[Val[T]]) -> string:
    return match (value, other):
        (Num { value }, found: Val[T]) => `{value} and {shown(found)}`
        (Text { text }, found: Val[T]) => `{text} with {shown(found)}`
        (Less, found: Val[T]) => `less {shown(found)}`
        (_, None) => `{shown(value)} alone`

fn given[T](value: Val[T], items: Union[list[T], T]) -> string:
    return match (value, items):
        (Num { value }, many: list[T]) => `{value + many.get(0)}`
        (Num { value }, one: T) => `{value * one}`
        (Text { text }, many: list[T]) => `{text}{many.get(0)}`
        (Text { text }, one: T) => `{one}{text}`
        (Less, _) => 'less'

fn main() -> None:
    let one = Val.Num { value: 1 }
    let word = Val.Text { text: 'w' }
    print(pair(one, Val.Less { inner: one }))
    print(pair(word, Val.Text { text: 'x' }))
    print(pair(Val.Less { inner: word }, word))
    print(pair(one, None))
    let many: Union[list[int32], int32] = [4]
    let single: Union[list[string], string] = 's'
    print(given(one, many))
    print(given(word, single))
