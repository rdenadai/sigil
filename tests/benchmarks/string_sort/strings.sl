import std.system.env as env

extern 'C' fn mark_phase(phase: int32) -> None

fn mark(phase: int32) -> None:
    unsafe:
        mark_phase(phase)

fn locate(values: list[string], key: string) -> int64:
    let low: int64 = 0
    let high = values.len()
    loop low < high:
        let mid = low + (high - low) // 2
        if values.get(mid) < key:
            low := mid + 1
        else:
            high := mid
    return low < values.len() and values.get(low) == key ? low : -1

fn main() -> None:
    let n = int64(env.args().get(0))
    let seed = int64(env.args().get(1))
    let shape = env.args().get(2)
    let prefix = shape == 'unicode' ? 'café/日本語/🐦/café/日本語/🐦/' : ''
    let values: list[string] = []
    let queries: list[string] = []
    mark(1)
    for i in 0..n:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let k = seed % 100000000
        if shape == 'duplicates':
            k := seed % 32
        if shape == 'sorted':
            k := i
        if shape == 'reverse':
            k := n - i - 1
        let word = `{prefix}{1000000000 + k}`
        values.append(word)
        queries.append(i % 2 == 0 ? word : `{word}!`)
    queries.append('')
    queries.append('~')
    mark(2)
    values.sort()
    mark(3)
    let manual: int64 = 0
    for key in queries:
        manual := (manual * 31 + locate(values, key) + 1) % 1000000007
    mark(4)
    let native: int64 = 0
    for key in queries:
        native := (native * 31 + (values.search(key) ?? -1) + 1) % 1000000007
    mark(0)
    print(manual)
    print(native)
    for word in values:
        print(word)
    let ties = ['bb', 'aa', 'c', 'dd', 'e']
    ties.sort(by=lambda word => word.len(), descending=true)
    print(ties)
