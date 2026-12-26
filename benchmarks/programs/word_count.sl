# Text as the keys of a map: words are made, counted, and sorted into lists of the ones that occur as often.

import std.system.env as env

fn main() -> None:
    let size = int32(env.args().get(0))
    let counts: map[string, int64] = {}
    let seed: int64 = 1
    for i in 0..size:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let word = `word-{seed // 8 % 5000}`
        counts.set(word, counts.get(word, 0) + 1)
    let groups: map[int64, list[string]] = {}
    for word in counts.keys():
        let count = counts.get(word, 0)
        if count not in groups:
            groups.set(count, [])
        groups.get(count, []).append(word)
    let checksum: int64 = 0
    for count in groups.keys():
        let words = groups.get(count, [])
        words.sort()
        for word in words:
            checksum := (checksum * 31 + count + int64(word.len()) + int64(word.slice(5, word.len()))) % 1000000007
    print(`{counts.len()} {checksum}`)
