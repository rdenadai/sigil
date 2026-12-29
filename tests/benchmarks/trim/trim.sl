import std.system.env as env

fn main() -> None:
    let args = env.args()
    let rounds = int32(args.get(0))
    let text = args.get(1)
    let total: int64 = 0
    for i in 0..rounds:
        total += text.trim().len()
        total += text.trim_start().len()
        total += text.trim_end().len()
    print(total)
