enum E:
    A { z: complex, s: string, l: list[string], t: tuple[complex, string] }
    B { z: Option[complex], u: Union[complex, string], r: Result[complex, string] }
    C

record R:
    e: E
    n: string

fn mk(n: int32) -> E:
    let c = complex(1.0, float64(n))
    let s = `s{n}`
    if n == 0:
        return E.A { z: c, s: s, l: [s, s], t: (c, s) }
    if n == 1:
        return E.B { z: c, u: c, r: Ok(c) }
    if n == 2:
        return E.B { z: None, u: s, r: Err(s) }
    return E.C

fn get(e: E) -> complex:
    return match e:
        A { z, l } => z + complex(float64(l.len()), 0.0)
        B { z: v: complex } => v
        B { u: w: complex } => w
        _ => complex(0.0, 0.0)

fn txt(e: E) -> string:
    return match e:
        A { t: (_, s) } => s
        B { u: s: string } => s
        B { r: Ok(v) } => `{v}`
        whole => `{whole}`

fn main() -> None:
    for i in range(4):
        let e = mk(i)
        print(e)
        print(get(e))
        print(txt(e))
        print(e == mk(i))
        print([e, mk(3)])
        print(R { e: e, n: 'x' })
        let r = R { e: mk(i), n: txt(e) }
        let r2 = R { ...r, n: 'y' }
        print(r2 == r)
        let t = (e, r)
        print(t)
        let o: Option[E] = e
        print(o)
        let u: Union[int32, E] = mk(i)
        print(u)
        match u:
            n: int32 => print(n)
            C => print('c')
            A { z } => print(z)
            other: E => print(other)
        let m = {'k': e}
        m.set('j', mk(i))
        print(m)
        e := mk(i)
        e := e
