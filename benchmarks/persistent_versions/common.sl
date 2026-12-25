import std.env as env
import std.fs as fs

export record Work:
    size: int64
    rounds: int64
    updates: int64
    save_history: bool
    read_rss: bool

export fn workload() -> Work:
    let args = env.args()
    let size = int64(args.get(0))
    let rounds = int64(args.get(1))
    let updates = int64(args.get(2))
    assert size > 0 and rounds > 0 and updates > 0 and updates <= size
    return Work {
        size: size, rounds: rounds, updates: updates,
        save_history: args.get(3) == 'many', read_rss: args.get(4) == 'rss'
    }

export fn initial(size: int64) -> list[int64]:
    let values: list[int64] = []
    for slot in 0..size:
        values.append(slot)
    return values

export fn expected(index: int64, generation: int64, updates: int64, stride: int64) -> int64:
    if index >= updates * stride:
        return index
    let first = index % stride + 1
    if generation < first:
        return index
    return generation - ((generation - first) % stride)

fn read_rss(status: string) -> int64:
    for line in status.split('\n'):
        if line.starts_with('VmRSS:'):
            return int64(line.slice(6, line.len()).trim().split(' ').get(0))
    return -1

export fn rss_kib(enabled: bool) -> int64:
    if not enabled:
        return -1
    return match fs.read_text('/proc/self/status'):
        Ok(status) => read_rss(status)
        Err(_) => -1
