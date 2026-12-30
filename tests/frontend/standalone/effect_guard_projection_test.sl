effect Ask:
    fn pick() -> int32:
        ...
effect Keep:
    fn enabled() -> bool:
        ...

fn project() -> int32 & {Ask}:
    const (name, ...rest) = (`hello {1}`, `world {2}`, 3)
    let answer = perform Ask.pick()
    const (other, base) = rest
    return answer + base + int32(len(name)) + int32(len(other))

test 'tuple rest is still available to every resumption':
    let result: int32 = handle project():
        effect Ask.pick():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(result, 37)

fn choose(values: list[string]) -> int32 & {Keep}:
    return match values:
        [head, ...tail] if perform Keep.enabled() => int32(len(head)) + int32(len(tail))
        _ => 0

test 'the match subject survives mutation of the original sequence':
    let values = [`first {1}`, `next {2}`]
    let result: int32 = handle choose(values):
        effect Keep.enabled():
            values.append('last')
            let a = resume true
            let b = resume false
            return a + b
    assert_eq(result, 8)
    assert_eq(values.len(), 3)

test 'a failed pattern never runs a guarded operation':
    let calls: int32 = 0
    let values: list[string] = []
    let result: int32 = handle choose(values):
        effect Keep.enabled():
            calls += 1
            return resume true
    assert_eq(calls, 0)
    assert_eq(result, 0)

class Offset:
    pub fn plus(self, value: int32) -> int32:
        return value + 10

fn decide(box: Option[Offset], number: int32) -> int32 & {Ask}:
    return match number:
        n if n > 0 and (box?.plus(perform Ask.pick()) ?? 0) > 10 => n
        _ => 9

test 'a short-circuited guard skips the optional method argument':
    let calls: int32 = 0
    let result: int32 = handle decide(Offset(), 0):
        effect Ask.pick():
            calls += 1
            return resume 2
    assert_eq(calls, 0)
    assert_eq(result, 9)
