effect Delay:
    fn read() -> int32:
        ...
    fn finish() -> int32:
        ...

fn collect() -> string & {Delay}:
    try:
        let sum: int32 = 0
        for item in 0..4:
            let selected = perform Delay.read()
            sum := sum + selected
        let last = perform Delay.finish()
        return `{sum}:{last}`
    finally:
        print('released')

fn batch() -> string & {Delay}:
    let result = handle collect():
        effect Delay.read():
            let current = resume 2
            return current
    return `<{result}>`

test 'each outer answer closes the range and returns its independent managed suffix':
    let result = handle batch():
        effect Delay.finish():
            let a = resume 1
            let b = resume 2
            return `{a}{b}`
        effect Delay.read() => resume 0
    assert_eq(result, '<8:1><8:2>')
