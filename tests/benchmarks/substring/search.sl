import std.system.env as env

fn main() -> None:
    let args = env.args()
    let rounds = int32(args.get(0))
    let s = args.get(1)
    let query = args.get(2)
    let total: int64 = 0
    for i in 0..rounds:
        if s.contains(query):
            total += 1
    print(total)
    print(query in s)
