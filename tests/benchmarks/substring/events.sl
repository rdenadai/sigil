import std.system.env as env

fn main() -> None:
    let args = env.args()
    let rounds = int32(args.get(0))
    let query = args.get(1)
    let events: list[string] = []
    for i in 0..1024:
        let what = i % 8 == 0 ? 'denied' : 'accepted'
        let item = `2026-07-22 14:22:36 [trace] usuário={i} /v1/messages {what}`
        events.append(i % 4 == 0 ? `\t{item}  ` : item)
    let total: int64 = 0
    for round in 0..rounds:
        for item in events:
            let event = item.trim()
            if query in event:
                total += event.len()
    print(total)
