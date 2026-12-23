enum Msg:
    Text { body: string }
    Data { numbers: list[int32], at: complex }
    Stop

fn show(m: Msg) -> string:
    return match m:
        Text { body } => body
        Data { numbers } => `data {numbers}`
        Stop => 'stop'

fn gen(n: int32) -> Iterator[Msg]:
    for i in range(n):
        yield Msg.Text { body: `g{i}` }
        yield Msg.Stop

fn walk(items: list[Msg]) -> Iterator[Msg]:
    for item in items:
        yield item
        yield again(item)

fn again(m: Msg) -> Msg:
    return match m:
        Text { body } => Msg.Text { body: `{body}!` }
        _ => m

async fn later(m: Msg) -> Msg:
    return match m:
        Stop => Msg.Text { body: `was stop {1}` }
        other => other

fn deco(m: Msg = Msg.Text { body: `dflt{1}` }) -> Msg:
    return m

fn unity(m: Msg = Msg.Stop) -> Msg:
    return m

fn apply(f: Callable[Msg, string], m: Msg) -> string:
    return f(m)

fn maker(m: Msg) -> Callable[int32, Msg]:
    let made: Callable[int32, Msg] = lambda n: int32 -> Msg => m
    return made

fn risky(n: int32) -> Result[Msg, Msg]:
    if n == 0:
        return Err(Msg.Stop)
    return Ok(Msg.Text { body: `ok{n}` })

fn chain(n: int32) -> Result[string, Msg]:
    let m = try risky(n)
    return Ok(show(m))

fn fact(n: int32) -> Msg:
    try:
        return Msg.Data { numbers: [n], at: complex(1.0, 2.0) }
    finally:
        print('fin')

async fn main() -> Result[None, PipelineError]:
    for m in gen(2):
        print(m)
    for m in walk([Msg.Text { body: `w{0}` }, Msg.Stop]):
        print(show(m))
    let it = gen(3)
    for m in it:
        print(m)
        break
    print(await later(Msg.Stop))
    let t = spawn(later(Msg.Data { numbers: [1], at: complex(0.0, 1.0) }))
    print(await t)
    print(deco())
    print(deco(Msg.Stop))
    print(unity())
    print(apply(show, Msg.Text { body: `f{1}` }))
    print(apply(lambda m: Msg -> string => `<{show(m)}>`, Msg.Stop))
    let k = maker(Msg.Text { body: `k{1}` })
    print(k(1))
    print(k(1) == k(1))
    print(risky(1))
    print(chain(0))
    print(chain(2))
    print(fact(3))
    print(fact(3) == fact(3))
    let xs = [Msg.Stop, Msg.Text { body: 'a' }]
    let (p, q) = (Msg.Stop, Msg.Text { body: `tq{1}` })
    print(q)
    print(p)
    let (h, rest) = (xs.get(0), xs)
    print(h)
    print(rest)
    let cond = xs.len() > 1 ? Msg.Text { body: `c{1}` } : Msg.Stop
    print(cond)
    print(cond == Msg.Stop or p == Msg.Stop)
    return Ok(None)
