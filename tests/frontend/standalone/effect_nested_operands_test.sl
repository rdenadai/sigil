effect Ask:
    fn next(key: string) -> string:
        ...

test 'nested operation operands suspend inside out':
    let r: string = handle (perform Ask.next(perform Ask.next('x'))):
        effect Ask.next(k):
            let one: string = resume `{k}1`
            let two: string = resume `{k}2`
            return `{one}|{two}`
    assert_eq(r, 'x11|x12|x21|x22')
