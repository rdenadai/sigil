effect Out:
    fn put(a0: string) -> string:
        ...
effect Two:
    fn pick(a0: string) -> string:
        ...
fn f2(p: string) -> string & {Out, Two}:
    let a: string = perform Two.pick(perform Out.put(p))
    try:
        return perform Out.put('c')
    finally:
        print('F')
fn g() -> string & {Out, Two}:
    return f2('p')
fn inner() -> string & {Two}:
    let v: string = 'v'
    v := handle `{v}{f2(v)}`:
        effect Out.put(v28):
            let got: string = resume 'd'
            v := got
            return got
    return v
fn main() -> None:
    let r3: string = handle inner():
        effect Two.pick(v):
            return resume v
    print(r3)
