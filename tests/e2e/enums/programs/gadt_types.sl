# The types around a match: unions, options and open lists. For docs/examples/03-advanced/15h-gadts.sl.

enum E[T]:
    N { value: int64 } -> E[int64]
    S { text: string } -> E[string]
    O { held: Option[int64] } -> E[Option[int64]]
    F { value: float64 } -> E[float64]
    L { value: list[int64] } -> E[list[int64]]

fn f[T](e: E[T], x: Union[T, string], y: Option[T], z: T) -> Option[T]:
    let grown: list[T] = []
    let kept = [z]
    match e:
        N { value } => grown.append(value)
        S { text } => kept.append(text)
        _ => print('-')
    print(grown)
    print(kept)
    return match e:
        N { value } => x is int64 ? x : y
        S { text } => match x:
            s: string => `{s}{text}`
        O { held } => held ?? 3
        L { value } => [...value, ...(y ?? []), ...z]
        F => 1

fn main() -> None:
    let n: E[int64] = E.N { value: 1 }
    print(f(n, int64(5), None, int64(6)))
    print(f(n, 'q', int64(8), int64(6)))
    print(f(E.S { text: 't' }, 'q', None, 'z'))
    print(f(E.F { value: 1.0 }, 'q', None, float64(2)))
    let held: Option[int64] = 4
    print(f(E.O { held: held }, held, None, held))
    print(f(E.L { value: [1] }, 's', [int64(2)], [int64(3)]))
