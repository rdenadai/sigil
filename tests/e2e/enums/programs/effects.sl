enum Msg:
    Text { body: string }
    Data { numbers: list[int32], at: float64 }
    Stop

effect Ask:
    fn next(last: Msg) -> Msg:
        ...

fn show(m: Msg) -> string:
    return match m:
        Text { body } => body
        Data { numbers } => `data {numbers}`
        Stop => 'stop'

fn talk() -> string & {Ask}:
    let a: Msg = perform Ask.next(Msg.Text { body: `hi{1}` })
    let b: Msg = perform Ask.next(a)
    return `{show(a)}/{show(b)}`

fn after(first: Msg, body: string) -> string & {Ask}:
    let again: Msg = perform Ask.next(first)
    return `{body} {show(again)}`

fn choose() -> string & {Ask}:
    let first: Msg = perform Ask.next(Msg.Stop)
    return match first:
        Text { body } => after(first, body)
        Data { numbers } => after(Msg.Text { body: `n{numbers.len()}` }, `d{numbers}`)
        Stop => 's'

fn inner() -> string & {Ask}:
    let first: Msg = perform Ask.next(Msg.Stop)
    return match first:
        Text { body } => `{body}{show(perform Ask.next(first))}`
        Data => show(perform Ask.next(Msg.Data { numbers: [3], at: 3.0 }))
        Stop => 's'

fn reply(last: Msg) -> Msg:
    return match last:
        Stop => Msg.Text { body: `from stop {1}` }
        other => Msg.Data { numbers: [int32(show(other).len())], at: 1.0 }

fn direct() -> string & {Ask}:
    return match perform Ask.next(Msg.Stop):
        Text { body } => body
        _ => 'other'

fn build() -> Msg & {Ask}:
    let many: list[Msg] = [Msg.Stop, perform Ask.next(Msg.Stop)]
    print(many)
    return perform Ask.next(perform Ask.next(Msg.Stop))

fn returned(m: Msg) -> Msg & {Ask}:
    let held = m
    for i in range(2):
        held := perform Ask.next(held)
    return held

fn main() -> None:
    let r: string = handle talk():
        effect Ask.next(last):
            print(last)
            let one: string = resume Msg.Data { numbers: [1, 2], at: 2.5 }
            let two: string = resume last
            return `[{one}|{two}]`
    print(r)
    let s: string = handle choose():
        effect Ask.next(last):
            let x: string = resume Msg.Data { numbers: [7], at: 0.0 }
            let y: string = resume Msg.Text { body: `y{2}` }
            let z: string = resume Msg.Stop
            return `[{x}|{y}|{z}]`
    print(s)
    let i: string = handle inner():
        effect Ask.next(last):
            let x: string = resume Msg.Data { numbers: [7], at: 0.0 }
            let y: string = resume Msg.Text { body: `y{2}` }
            let z: string = resume Msg.Stop
            return `[{x}|{y}|{z}]`
    print(i)
    let d: string = handle direct():
        effect Ask.next(last) => resume Msg.Text { body: `y{2}` }
    print(d)
    let b: Msg = handle build():
        effect Ask.next(last):
            return resume reply(last)
    print(b)
    let q: Msg = handle returned(Msg.Text { body: `q{1}` }):
        effect Ask.next(last):
            let a: Msg = resume Msg.Data { numbers: [1], at: 1.5 }
            let b: Msg = resume last
            print(a)
            print(b)
            return a
    print(q)
    let ab: Msg = handle returned(Msg.Text { body: `q{1}` }):
        effect Ask.next(last) => abort last
    print(ab)
