let start: Mode = Mode.On { since: `t{0}` }
const OFF = Mode.Off
let chosen: Mode = later()

fn later() -> Mode:
    return Mode.On { since: 'later' }

record Config:
    mode: Mode = Mode.On { since: 'cfg' }
    other: Mode = Mode.Off

enum Mode:
    On { since: string, retries: list[int32] = [1, 2], sub: Option[Mode] = Mode.Off }
    Off

class Machine:
    static mode: Mode = Mode.Off
    static count: int32 = 0
    own: Mode = Mode.On { since: 'own' }

    static fn flip() -> Mode:
        Machine.mode := Mode.On { since: `flip{1}` }
        return Machine.mode

    pub fn get(self) -> Mode:
        return self.own

fn since(m: Mode) -> string:
    return match m:
        On { since } => since
        Off => 'off'

fn make() -> Mode:
    return Mode.On { since: `made{1}`, sub: None }

fn twice(m: Mode) -> tuple[Mode, Mode]:
    return (m, m)

fn rename(m: Mode) -> Mode:
    return match m:
        On { since: s, retries: r, sub } as whole if s.len() > 100 => whole
        On { retries, ..._ } => Mode.On { since: 'ren', retries: retries }
        Off => m

fn main() -> None:
    print(start)
    print(OFF)
    print(chosen)
    print(Config {})
    print(Machine.mode)
    print(Machine.flip())
    print(Machine.mode)
    print(Machine().get())
    print(since(make()))
    print(match make():
        On { since } => since
        Off => '')
    let (a, b) = twice(make())
    print(a == b)
    print(rename(make()))
    print(rename(Mode.Off))
    start := make()
    print(start)
    start := OFF
    let list_of = [make(), OFF]
    let copy = list_of
    copy.append(make())
    print(list_of.len())
    make()
    let n = 0
    loop n < 3:
        let m = make()
        n := n + 1
        if n == 2:
            break
    print(since(list_of.get(0)))
    print(make() == make())
    print(make() == Mode.Off)
    print(Mode.Off is not None)
