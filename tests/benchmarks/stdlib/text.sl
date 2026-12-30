# Composed string work (#700): each operation alone and the whole pipeline. Arguments: operation, data, count.

import std.system.env as env

fn lines_of(data: string) -> list[string]:
    if data == 'ascii':
        return ['  Alpha,Beta,Gamma  ', 'delta,EPSILON,banana', '\tone, two ,three\n', 'aaaa,bbbb,cccc']
    if data == 'unicode':
        return ['  Maçã,AÇÚCAR,pão  ', 'ΟΔΟΣ ΣΟΦΟΣ,Σ,ΑΣ.', 'Straße,İstanbul,🦊 raposa', ' Ω,ﬁm,ǅ ']
    if data == 'unchanged':
        return ['lower,kept,text', 'no,x,here', 'plain,words,only', 'same,line,out']
    if data == 'empty':
        return [',,,', '', '   ', ',a,,b,']
    if data == 'nul':
        return ['a\0b,c\0,\0d', '\0,\0\0', ' A\0 ,b', 'x,y\0z']
    # records: what the template operation makes, already built
    if data == 'records':
        return [record_of(0), record_of(1), record_of(2), record_of(3)]
    # long: representative log lines, 64 times wider
    return ['  Banana,APPLE,cherry '.repeat(64), 'kiwi,Mango,papaya,'.repeat(64)]

fn record_of(i: int64) -> string:
    return `  Item-{i},{i * 37 % 1000} ,{i * i}  `

fn processed(line: string) -> string:
    let pieces: list[string] = []
    for piece in line.trim().split(','):
        pieces.append(piece.lower().replace('a', 'xy'))
    return '|'.join(pieces)

fn emit(text: string, show: bool) -> int64:
    if show:
        print(`[{text}]`)
    return int64(len(text))

fn step(operation: string, lines: list[string], parts: list[list[string]], i: int64, show: bool) -> int64:
    let line = lines.get(i)
    if operation == 'template':
        return emit(record_of(i), show)
    if operation == 'trim':
        return emit(line.trim(), show)
    if operation == 'split':
        let found = line.split(',')
        if show:
            print(`{len(found)}:[{'/'.join(found)}]`)
        return int64(len(found))
    if operation == 'lower':
        return emit(line.lower(), show)
    if operation == 'upper':
        return emit(line.upper(), show)
    if operation == 'replace':
        return emit(line.replace('a', 'xy'), show)
    if operation == 'join':
        return emit('|'.join(parts.get(i)), show)
    if operation == 'pipeline':
        return emit(processed(line), show)
    return emit(processed(record_of(i)), show)

fn main() -> None:
    let args = env.args()
    let operation = args.get(0)
    let lines = lines_of(args.get(1))
    let count = int64(args.get(2))
    let parts: list[list[string]] = []
    for line in lines:
        parts.append(line.split(','))
    let size = int64(len(lines))
    let total: int64 = 0
    for i in 0..count:
        total += step(operation, lines, parts, i % size, false)
    for i in 0..size:
        step(operation, lines, parts, i, true)
    print(total)
