import std.system.env as env
import std.numbers.stats as stats
import std.numbers.math as math

fn controls() -> None:
    let a: Matrix[int32] = m![[3, 1], [2, 10]]
    let b: Matrix[int8] = m![[-4, 1, 2], [3, 5, -2]]
    let c: Matrix[float32] = m![[1, 1], [3, -1]]
    print(stats.describe(a))
    print(stats.describe(b))
    print(stats.describe(c))
    print(stats.describe(m![[2, -1], [-5, 10]]))
    print(a)
    print(stats.describe([math.NAN, 2.0, 3.0]))
    print(stats.describe([1.0, math.INFINITY]))
    print(stats.describe([math.INFINITY, math.INFINITY]))
    print(stats.describe([-math.INFINITY, math.INFINITY]))
    print(stats.describe([-1.79e308, 1.79e308]))
    print(stats.describe([0.0, -0.0, -0.0, 0.0]))
    print(stats.describe([1.0e16, 1.0, -1.0e16]))
    print(stats.describe([5.0]))
    print(stats.describe([-4.0, -4.0, -4.0, -4.0]))

fn main() -> None:
    let n = int64(env.args().get(0))
    if n < 0:
        controls()
        return
    let shape = env.args().get(1)
    let rounds = int64(env.args().get(2))
    let seed = int64(env.args().get(3))
    let values: list[float64] = []
    for i in 0..n:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let v = shape == 'reverse' ? n - i : (shape == 'sorted' ? i : seed % 10000000)
        values.append(float64(v) / 8.0)
    for r in 0..rounds:
        print(stats.describe(values))
        if n > 0:
            values.set(0, float64(r))
