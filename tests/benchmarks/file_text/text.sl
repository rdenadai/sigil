import std.system.env as env
import std.chrono.time as time
import std.files.fs as fs
from std.files.io import IoError

fn fold(hash: int64, line: string) -> int64:
    for c in line:
        hash := (hash * 31 + int64(c)) % 1000000007
    return (hash * 31 + 10) % 1000000007

fn main() -> Result[None, IoError]:
    let args = env.args()
    let mode = args.get(0)
    let path = args.get(1)
    let count = int32(args.get(2))
    let final = args.get(3) == 'yes'
    let hash: int64 = 0
    let phase: int64 = 0
    let total: int64 = 0
    let start = time.monotonic()
    if mode == 'write' or mode == 'stream-write':
        let rows: list[string] = []
        for i in 0..count:
            let end = final or i + 1 < count ? '\n' : ''
            rows.append(`{i} café\0🦊{end}`)
        if mode == 'write':
            let text = ''.join(rows)
            phase := start.elapsed().nanoseconds()
            try fs.write_text(path, text)
            total := start.elapsed().nanoseconds()
        else:
            phase := start.elapsed().nanoseconds()
            let file = try fs.create(path)
            for row in rows:
                try file.write(row)
            try file.close()
            total := start.elapsed().nanoseconds()
    else if mode == 'read':
        let text = try fs.read_text(path)
        phase := start.elapsed().nanoseconds()
        for line in text.lines():
            hash := fold(hash, line)
        total := start.elapsed().nanoseconds()
    else if mode == 'stream-read':
        let file = try fs.open(path)
        loop:
            let row = try file.read_line()
            if row is None:
                break
            hash := fold(hash, row ?? '')
        try file.close()
        total := start.elapsed().nanoseconds()
    else if mode == 'partial':
        let file = try fs.open(path)
        let part = try file.read(16)
        print((part ?? []).len())
        let rest = try file.read_exact(1)
        try file.close()
    else:
        assert false
    print(`{hash} {phase} {total}`)
    return Ok(None)
