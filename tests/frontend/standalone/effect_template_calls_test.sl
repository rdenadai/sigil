effect Channel:
    fn get(name: string) -> string:
        ...
    fn put(value: string) -> string:
        ...

fn bridge(name: string, completed: string) -> string & {Channel}:
    let a: string = perform Channel.get(name)
    print(a)
    try:
        return perform Channel.put(completed)
    finally:
        print(`released {a}`)

test 'a template keeps arguments and cleanup visible across nested request copies':
    let name: string = 'before'
    let result: string = handle `{name}{bridge(name, '!')}`:
        effect Channel.get(key):
            name := 'after'
            let first: string = resume key
            let second: string = resume name
            return `{first}/{second}`
        effect Channel.put(value):
            let one: string = resume value
            let two: string = resume `{value}{value}`
            return `{one}|{two}`
    assert_eq(result, 'before!|before!!/before!|before!!')
    assert_eq(name, 'after')
