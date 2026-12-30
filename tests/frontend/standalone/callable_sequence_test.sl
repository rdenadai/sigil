fn text(value: int32) -> string:
    return `{value}`

test 'a function and a capturing lambda share their declared collection type':
    let suffix = 'captured'
    let actions: list[Callable[int32, string]] = [text, lambda v: int32 -> string => suffix]
    let output: string = ''
    for action in actions:
        output := `{output}{action(7)}`
    assert_eq(output, '7captured')
