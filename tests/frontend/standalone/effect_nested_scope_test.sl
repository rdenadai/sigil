effect Ask:
    fn number() -> int32:
        ...

fn delayed(log: list[string]) -> int32 & {Ask}:
    let first = perform Ask.number()
    try:
        return first
    finally:
        log.append('end')

test 'an unentered cleanup runs once per completed copy':
    let log: list[string] = []
    let result = handle delayed(log):
        effect Ask.number():
            let first = resume 3
            let second = resume 4
            return first + second
    assert_eq(result, 7)
    assert_eq(log, ['end', 'end'])

fn nested(label: string) -> int32 & {Ask}:
    try:
        try:
            return perform Ask.number()
        finally:
            let copy = label
            print(copy)
    finally:
        print('outer')

test 'nested cleanup can own its own local in every copy':
    let result = handle nested('local'):
        effect Ask.number():
            let first = resume 2
            let second = resume 3
            return first + second
    assert_eq(result, 5)
