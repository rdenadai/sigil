effect Choice:
    fn pick(label: string) -> int32:
        ...

fn again(n: int32) -> int32:
    return 100

fn build() -> int32 & {Choice}:
    let k: int32 = 3
    fn again(n: int32) -> int32 & {Choice}:
        if n == 0:
            return k
        return perform Choice.pick('b') + again(n - 1)
    let p: int32 = perform Choice.pick('a')
    return p * 10 + again(1)

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a * 100 + b
    print(found)
