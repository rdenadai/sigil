# A match needs no `_` for variants that its type cannot have, also in the parts of a value.
enum Val[T]:
    Num { value: int32 } -> Val[int32]
    Text { text: string } -> Val[string]
    Less { inner: Val[T] }

record Pair[T]:
    left: Val[T]
    right: Val[T]

fn number(value: Result[string, Val[int32]]) -> string:
    return match value:
        Ok(text) => text
        Err(Num { value }) => `number {value}`
        Err(Less) => 'less'

fn mixed(value: tuple[Val[int32], Option[Val[string]]]) -> string:
    return match value:
        (Num { value }, Text { text }) => `{value} {text}`
        (Num, None) => 'alone'
        (Less, _) => 'less first'
        (_, Less) => 'less last'

fn shown[T](value: Val[T]) -> string:
    return match value:
        Num { value } => `{value}`
        Text { text } => text
        Less { inner } => `-{shown(inner)}`

# `left` and `right` have one type, so a number and a text never meet.
fn both[T](pair: Pair[T]) -> string:
    return match pair:
        Pair { left: Num { value }, right: Num { value: other } } => `{value + other}`
        Pair { left: Text { text }, right: Text { text: other } } => `{text}{other}`
        Pair { left: Less { inner }, right } => `less {shown(inner)} {shown(right)}`
        Pair { left, right: Less { inner } } => `{shown(left)} less {shown(inner)}`

fn found[T](value: Option[Result[Val[T], string]]) -> string:
    return match value:
        None => 'none'
        Ok(Num { value }) => `{value * 2}`
        Ok(Text { text }) => `{text}!`
        Ok(Less { inner }) => shown(inner)
        Err(why) => why

fn main() -> None:
    print(number(Ok('fine')))
    print(number(Err(Val.Num { value: 3 })))
    print(number(Err(Val.Less { inner: Val.Num { value: 3 } })))

    let one = Val.Num { value: 1 }
    let word = Val.Text { text: 'w' }
    print(mixed((one, word)))
    print(mixed((one, None)))
    print(mixed((Val.Less { inner: one }, word)))
    print(mixed((one, Val.Less { inner: word })))

    print(both(Pair { left: one, right: Val.Num { value: 4 } }))
    print(both(Pair { left: word, right: Val.Text { text: 'x' } }))
    print(both(Pair { left: Val.Less { inner: word }, right: word }))
    print(both(Pair { left: one, right: Val.Less { inner: one } }))

    let absent: Option[Result[Val[string], string]] = None
    let bad: Option[Result[Val[int32], string]] = Err('bad')
    let good: Option[Result[Val[string], string]] = Ok(word)
    let twice: Option[Result[Val[int32], string]] = Ok(one)
    print(found(absent))
    print(found(bad))
    print(found(good))
    print(found(twice))
