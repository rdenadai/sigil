effect Signal:
    fn text() -> string:
        ...
    fn number(prefix: string) -> int32:
        ...
effect Decision:
    fn decide() -> bool:
        ...

fn describe() -> string & {Signal}:
    let prefix = perform Signal.text()
    let value = perform Signal.number(prefix)
    return `{prefix}{value}`

test 'distinct clauses share outer slots while each branch retains its own typed payload':
    let first_calls: int32 = 0
    let second_calls: int32 = 0
    let value = handle describe():
        effect Signal.number(prefix):
            second_calls += 1
            let a = resume int32(len(prefix))
            let b = resume 0
            return `{a}+{b}`
        effect Signal.text():
            first_calls += 1
            let a = resume 'ab'
            let b = resume 'c'
            return `{a}|{b}`
    assert_eq(first_calls, 1)
    assert_eq(second_calls, 2)
    assert_eq(value, 'ab2+ab0|c1+c0')

fn decide(events: list[string]) -> int32 & {Decision}:
    try:
        if perform Decision.decide():
            return 10
        else:
            return 20
    finally:
        events.append('done')

test 'branch conditions unwind finally for two copies and their original':
    let events: list[string] = []
    let result = handle decide(events):
        effect Decision.decide():
            let a = resume true
            let b = resume false
            return a + b
    assert_eq(result, 30)
    assert_eq(events.len(), 3)

effect Step:
    fn number() -> int32:
        ...

fn indices(value: string) -> int32 & {Step}:
    let total: int32 = 0
    for index, scalar in value:
        let answer = perform Step.number()
        total := total + answer + int32(index)
    return total

test 'string loop snapshots separate UTF-8 byte position and scalar ordinal':
    let result = handle indices('é🙂'):
        effect Step.number():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(result, 16)

class Box[T]:
    pub items: list[T]
    pub fn new(items: list[T]):
        self.items = items
    pub fn contains(self, item: T) -> bool:
        return item in self.items

effect Prompt:
    fn text() -> string:
        ...

fn asks(box: Box[string]) -> string & {Prompt}:
    return match perform Prompt.text():
        name if any(name, perform Prompt.text()) in all(box, box) => `{name}!`
        _ => 'none'

test 'guard and subject retain independent answers and a generic constructor argument':
    let result = handle asks(Box(['yes'])):
        effect Prompt.text():
            let a = resume 'yes'
            let b = resume 'no'
            return `{a}|{b}`
    assert_eq(result, 'yes!|yes!|no!|none')
