effect Request:
    fn next() -> int32:
        ...
    fn label(number: int32) -> string:
        ...

fn formatted() -> string & {Request}:
    return perform Request.label(perform Request.next())

test 'the inner request suspends before a surrounding operation is dispatched':
    let text = handle formatted():
        effect Request.next():
            let a = resume 1
            let b = resume 2
            return `{a}/{b}`
        effect Request.label(value) => resume `label{value}`
    assert_eq(text, 'label1/label2')

effect Pause:
    fn now() -> int32:
        ...

fn pending(label: string) -> Result[int32, string] & {Pause}:
    let result: Result[int32, string] = Err(label)
    perform Pause.now()
    return result

fn wrapper(label: string) -> int32 & {Pause}:
    let _ = pending(label)
    return 7

test 'discarding a resumed result releases each copy of the managed error':
    let text = 'managed'
    let result = handle wrapper(text):
        effect Pause.now():
            let first = resume 1
            let second = resume 2
            return first + second
    assert_eq(result, 14)
    assert_eq(text, 'managed')

effect PairRequest:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pair_total() -> int32 & {PairRequest}:
    let a = perform PairRequest.first()
    let b = perform PairRequest.second()
    return a + b

fn dispatch(callback: Callable[int32] & {PairRequest}, offset: int32) -> int32 & {PairRequest}:
    return handle callback():
        effect PairRequest.second():
            offset := offset + 1
            return resume offset

test 'each copied callback sees its own mutable scalar':
    let result = handle dispatch(pair_total, 1):
        effect PairRequest.first():
            let a = resume 1
            let b = resume 2
            return a + b
        effect PairRequest.second() => resume 99
    assert_eq(result, 7)
