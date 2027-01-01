effect Ask:
    fn next() -> int32:
        ...

fn counted() -> int32 & {Ask}:
    let count: int32 = 0
    let sum: int32 = 0
    loop count < 3:
        let answer = perform Ask.next()
        sum := sum + answer
        count := count + 1
    return sum

fn stepped() -> int32 & {Ask}:
    let count: int32 = 0
    let sum: int32 = 0
    loop:
        let answer = perform Ask.next()
        sum := sum + answer
        count := count + 1
        if count >= 2:
            break
        else:
            continue
    return sum

fn nested() -> int32 & {Ask}:
    let sum: int32 = 0
    for i in 0..2:
        for j in 0..3:
            let answer = perform Ask.next()
            sum := sum + answer
    return sum

fn labeled() -> int32 & {Ask}:
    let sum: int32 = 0
    for index in 0..2:
        let label = 'xy'
        let answer = perform Ask.next()
        sum := sum + answer + int32(len(label))
    return sum

test 'the first and second answer each advance a private loop counter':
    let before = handle counted():
        effect Ask.next():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(before, 36)
    let after = handle stepped():
        effect Ask.next():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(after, 12)

test 'a nested loop keeps every remaining inner and outer iteration':
    let total = handle nested():
        effect Ask.next():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(total, 576)

test 'a managed literal inside the loop stays available to every answer':
    let total = handle labeled():
        effect Ask.next():
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(total, 28)

effect Pick:
    fn take() -> int32:
        ...
    fn outer() -> int32:
        ...

fn report() -> int32 & {Pick}:
    let n = perform Pick.take()
    print(n)
    return n

fn visit(flags: list[bool]) -> int32 & {Pick}:
    return handle report():
        effect Pick.take():
            for flag in flags:
                if flag:
                    let value = perform Pick.outer()
                    resume value
                    break
            return 9

test 'a resumed partial loop exits on break before reading a second active item':
    let flags: list[bool] = [false, true, true]
    let calls: int32 = 0
    let result = handle visit(flags):
        effect Pick.take() => resume 0
        effect Pick.outer():
            calls += 1
            let a = resume 1
            let b = resume 2
            return a + b
    assert_eq(calls, 1)
    assert_eq(result, 18)

fn collect_many() -> int32 & {Pick}:
    let total: int32 = 0
    for i in 0..20000:
        total := total + perform Pick.take()
        total := total + perform Pick.outer()
    return total

test 'a sibling operation can answer directly while a fold defers its suffix':
    let total = handle collect_many():
        effect Pick.take():
            let result = resume 1
            return result + 2
        effect Pick.outer() => resume 1
    assert_eq(total, 80000)

fn stop_after_loop() -> int32 & {Pick}:
    try:
        let total: int32 = 0
        for i in 0..2:
            total := total + perform Pick.take()
        return total + perform Pick.outer()
    finally:
        print('finished')

test 'an abort from a sibling operation discards pending suffixes':
    let seen: int32 = 0
    let total = handle stop_after_loop():
        effect Pick.take():
            let result = resume 1
            seen += 1
            return result + 1
        effect Pick.outer() => abort 17
    assert_eq(total, 17)
    assert_eq(seen, 0)
