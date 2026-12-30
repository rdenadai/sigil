class Counter:
    value: int32 = 3

fn main():
    let counter = Counter()
    let base = 7

    fn bump() -> int32:
        let snapshot = base
        print(snapshot--)
        print(snapshot)
        return counter.value++

    print(bump())
    print(counter.value)
    print(base)
