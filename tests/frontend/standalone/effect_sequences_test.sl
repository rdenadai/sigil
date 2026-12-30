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

fn tally_many() -> int32 & {Step}:
    let total: int32 = 0
    for index in 0..200000:
        let item: int32 = perform Step.number()
        total := total + item
    return total

test 'the terminal resume of a branching clause is dispatched without stack growth':
    let count: int32 = 0
    let total = handle tally_many():
        effect Step.number():
            if count < 0:
                let _ = resume 0
            count += 1
            return resume 1
    assert_eq(total, 200000)
    assert_eq(count, 200000)

test 'return abort unwinds pending clauses even after the inner branch has returned':
    let seen: list[string] = []
    let result = handle describe():
        effect Signal.text():
            let text = resume 'a'
            seen.append('unexpected')
            return text
        effect Signal.number(prefix):
            let n = resume 7
            seen.append(n)
            return abort 'finished'
    assert_eq(result, 'finished')
    assert_eq(seen, ['a7'])

protocol Duplicate:
    n: int32
    fn duplicate(self) -> Self & {Step}:
        ...

class Stamp[T]:
    n: int32 = 42
    fn duplicate(self) -> Stamp[T] & {Step}:
        perform Step.number()
        return self

test 'a protocol self result retains the witness of the concrete generic receiver':
    let source: Duplicate = Stamp[string]()
    let result: Duplicate = handle source.duplicate():
        effect Step.number():
            let first: Duplicate = resume 1
            let second: Duplicate = resume 2
            return first
    assert_eq(result.n, 42)
    assert_eq(source.n, 42)

fn suffix_value() -> int32:
    return 10

class Render:
    fn to_string(self) -> string & {Prompt}:
        return perform Prompt.text()
    fn join(self, left: int32, right: int32) -> int32:
        return left + right

test 'a leading interpolation resumes into every suffix':
    let render = Render()
    let text = handle `{render}{suffix_value()}`:
        effect Prompt.text():
            let a = resume 'a'
            let b = resume 'b'
            return `{a}:{b}`
    assert_eq(text, 'a10:b10')

test 'a method suspends in source order before arranging named inputs':
    let render = Render()
    let total = handle render.join(right=perform Step.number(), left=suffix_value()):
        effect Step.number():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(total, 23)

fn finish(callback: Callable[int32] & {Choice}, events: list[int32]) -> int32 & {Choice}:
    let result = handle callback():
        effect Choice.first():
            let branch = resume 1
            try:
                return branch
            finally:
                events.append(1)
    return result

test 'a finally entered after resume belongs only to completed continuations':
    let events: list[int32] = []
    let result = handle finish(choose, events):
        effect Choice.first() => resume 0
        effect Choice.second():
            let a = resume 2
            let b = resume 3
            return a + b
    assert_eq(result, 7)
    assert_eq(events, [1, 1])

fn reject(n: int32) -> Result[int32, string]:
    return Err(`bad {n}`)

fn recover() -> Result[int32, string] & {Step}:
    let out: int32 = 0
    try:
        let answer = perform Step.number()
        out := try reject(answer)
    catch error:
        out := int32(len(error))
    return Ok(out)

test 'a catch receives each resumed branch error in its own frame':
    let answer = handle recover():
        effect Step.number():
            let first = resume 9
            let second = resume 10
            return second
    match answer:
        Ok(n) => assert_eq(n, 6)
        Err(reason) => assert_eq(reason, 'unreachable')

class Tag[T]:
    fn to_string(self) -> string & {Prompt}:
        return perform Prompt.text()

test 'a specialized receiver can request a replacement in a template':
    let tag = Tag[int32]()
    let text = handle `<{tag}>`:
        effect Prompt.text():
            let a = resume 'a'
            let b = resume 'b'
            return `{a}{b}`
    assert_eq(text, '<a><b>')

fn use_concrete(f: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    return choose

@use_concrete
fn decorated_choice() -> int32 & {Choice}:
    return 80 + perform Choice.first()

fn decorate_route() -> int32 & {Choice}:
    return handle decorated_choice():
        effect Choice.first():
            let first = resume 1
            let second = resume 2
            return first + second

test 'a partial handler resumes a decorator replacement with its own suffix':
    let value = handle decorate_route():
        effect Choice.first() => resume 0
        effect Choice.second() => resume 3
    assert_eq(value, 9)
