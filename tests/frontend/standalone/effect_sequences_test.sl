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

effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first = perform Choice.first()
    let second = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, base: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second():
            let a = resume base
            let b = resume 0
            return a + b

test 'a partial handler starts fresh after each forwarded request':
    let total = handle route(choose, 5):
        effect Choice.first():
            let a = resume 1
            let b = resume 2
            return a + b
        effect Choice.second() => resume 100
    assert_eq(total, 16)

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

effect Stage:
    fn begin() -> int32:
        ...
    fn next(index: int32) -> int32:
        ...

fn pair() -> int32 & {Stage}:
    let index = perform Stage.begin()
    return perform Stage.next(index)

fn visit(action: Callable[int32] & {Stage}) -> int32 & {Stage}:
    return handle action():
        effect Stage.begin():
            for index in 0..2:
                resume index
            return 5

fn sample(action: Callable[int32] & {Stage}) -> int32 & {Stage}:
    return handle action():
        effect Stage.begin():
            for index in range(0, 50000, 1):
                if index == 3:
                    resume index
            return 7

test 'each resumed copy advances through the later range elements':
    let calls: list[int32] = []
    let result = handle visit(pair):
        effect Stage.begin() => resume 0
        effect Stage.next(index):
            calls.append(index)
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(result, 20)
    assert_eq(calls, [0, 1, 1])

test 'a forwarded range guard restarts only the chosen element':
    let calls: list[int32] = []
    let result = handle sample(pair):
        effect Stage.begin() => resume 0
        effect Stage.next(index):
            calls.append(index)
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(result, 14)
    assert_eq(calls, [3])

fn tally(count: int32) -> int32 & {Step}:
    let total: int32 = 0
    for i in 0..count:
        total := total + perform Step.number()
    return total

test 'a deep loop unwinds one clause cleanup per pending caller without growing the stack':
    let closed = 0
    let total = handle tally(200000):
        effect Step.number():
            try:
                return resume 1
            finally:
                closed += 1
    assert_eq(total, 200000)
    assert_eq(closed, 200000)

test 'a clause cleanup runs after returning from its selected suffix branch':
    let seen: list[int32] = []
    let total = handle tally(3):
        effect Step.number():
            try:
                let n = resume 1
                seen.append(n)
                return n + 1
            finally:
                seen.append(0)
    assert_eq(total, 6)
    assert_eq(seen, [3, 0, 4, 0, 5, 0])

test 'aborting a later typed operation skips the first clause suffix':
    let after = false
    let value = handle describe():
        effect Signal.text():
            let first = resume 'tag'
            after := true
            return first
        effect Signal.number(prefix):
            let before = resume 7
            abort `{before}!`
    assert_eq(value, 'tag7!')
    assert_eq(after, false)

test 'the last matching iteration resumes without growing the call stack':
    let result = handle tally(200000):
        effect Step.number():
            let highest: int32 = 0
            for index in 1..3:
                if index == 2:
                    let n: int32 = resume index
                    if n > highest:
                        highest := n
            return highest
    assert_eq(result, 400000)

fn select() -> int32 & {Step}:
    let n = perform Step.number()
    return match perform Step.number():
        0 => n + 10
        _ => n + 20

test 'a match subject can suspend again after a first binding':
    let result = handle select():
        effect Step.number():
            let a = resume 0
            let b = resume 2
            return a + b
    assert_eq(result, 64)

fn prefix(calls: list[int32]) -> int32:
    calls.append(1)
    return 10

fn compare(calls: list[int32]) -> int32 & {Step}:
    if prefix(calls) < perform Step.number():
        return 1
    else:
        return 0

test 'a comparison keeps the prefix evaluated before a request':
    let calls: list[int32] = []
    let result = handle compare(calls):
        effect Step.number():
            let a = resume 11
            let b = resume 9
            return a + b
    assert_eq(result, 1)
    assert_eq(calls, [1])
