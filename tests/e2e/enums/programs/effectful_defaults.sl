effect Ask:
    fn next() -> int32:
        ...

record R:
    n: int32 = perform Ask.next()
    s: string = 'r'

enum A:
    X { n: int32 = perform Ask.next(), s: string = `d{1}` }
    Y

fn mk() -> A & {Ask}:
    return A.X { s: `m{2}` }

fn mk2() -> A & {Ask}:
    return A.X { n: perform Ask.next(), s: `q{perform Ask.next()}` }

fn mk3() -> list[A] & {Ask}:
    let a = [mk(), A.Y, mk2()]
    let b = A.X {}
    a.append(b)
    return a

fn mk4() -> R & {Ask}:
    return R {}

fn main() -> None:
    let r: R = handle mk4():
        effect Ask.next() => resume 4
    print(r)
    let a: A = handle mk():
        effect Ask.next() => resume 5
    print(a)
    let b: list[A] = handle mk3():
        effect Ask.next():
            let x: list[A] = resume 1
            let y: list[A] = resume 2
            return [x.get(0), ...y]
    print(b)
