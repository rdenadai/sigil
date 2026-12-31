effect Pick:
    fn weight() -> int32:
        ...

record Line:
    name: string
    cost: int32

fn describe(lines: list[Line]) -> string & {Pick}:
    let output: string = ''
    for line in lines:
        output := `{output}{line.name}{line.cost * perform Pick.weight()}`
    return output

test 'each answer owns its template accumulator and record projection':
    let lines: list[Line] = [Line { name: 'a', cost: 1 }, Line { name: 'b', cost: 2 }]
    let output = handle describe(lines):
        effect Pick.weight():
            let first = resume 1
            let second = resume 2
            return `{first}|{second}`
    assert_eq(output, 'a1b2|a1b4|a2b2|a2b4')
