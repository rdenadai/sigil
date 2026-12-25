# Text: lines are written with a template, then split, trimmed, compared and read as numbers.

import std.system.env as env

fn main() -> None:
    let size = int32(env.args().get(0))
    let lines: list[string] = []
    let seed: int64 = 1
    for i in 0..size:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let name = seed % 3 == 0 ? 'maçã' : 'pear'
        lines.append(` {name}, {seed // 8 % 1000} ,{i}`)
    let text = '\n'.join(lines)
    let checksum: int64 = 0
    for line in text.split('\n'):
        let parts = line.split(',')
        let amount = int64(parts.get(1).trim())
        if parts.get(0).trim() == 'pear':
            amount += int64(parts.get(2))
        checksum := (checksum * 31 + amount) % 1000000007
    print(checksum)
