effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32], remaining: int32) -> int32 & {Choice}:
    if remaining > 0:
        return choose(shared, remaining - 1) + 1
    else:
        return perform Choice.pick() + int32(len(shared))

test 'recursive branches read shared list state at each resumed leaf':
    let shared: list[int32] = [1]
    let result: int32 = handle choose(shared, 3):
        effect Choice.pick():
            let first: int32 = resume 1
            shared.append(9)
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    assert_eq(result, 12)
    assert_eq(len(shared), 2)
