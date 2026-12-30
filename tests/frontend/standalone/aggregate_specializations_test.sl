record Cell[T]:
    value: T
    label: string

fn display[T](value: Union[T, string]) -> string:
    return match value:
        first: T => 'first'
        text: string => text

fn with_default[T](value: Result[T, string], fallback: T) -> T:
    return match value:
        Ok(payload) => payload
        Err(_) => fallback

fn keep[T](values: list[Option[T]]) -> list[Option[T]]:
    return values

test 'a repeated union member keeps one tag and uses the first matching arm':
    let name: Union[string] = `same {1}`
    assert_eq(display[string](name), 'first')
    let other: Union[int32, string] = `other {2}`
    assert_eq(display[int32](other), 'other 2')

test 'a widened record inside a list owns its copied fields':
    let source: list[Cell[list[int32]]] = [Cell { value: [7], label: `kept {7}` }]
    let copies: list[Cell[list[int64]]] = [...source]
    let first = copies.get(0)
    assert_eq(first.label, 'kept 7')
    assert_eq(first.value.get(0), int64(7))
    assert_eq(source.get(0).value.get(0), 7)

test 'a concrete sibling fills the empty success payload and the optional element':
    let empty = with_default(Ok([]), [3])
    assert_eq(empty.len(), int64(0))
    let values = keep([`name {4}`, None])
    assert_eq(values.get(0) ?? '', 'name 4')
    assert_eq(values.get(1) is None, true)
