import std.system.env as env

const N = comptime 4096

pure fn count(values: array[int32, N], n: int32) -> int64:
    requires 0 <= n <= N
    let total: int64 = 0
    for i in 0..n:
        invariant total <= int64(i)
        if values.get(i) < 500:
            total += 1
    return total

# Each of the i inputs is an int32. Even at N, both products fit int64.
pure fn bounded(values: array[int32, N], n: int32) -> int64:
    requires 0 <= n <= N
    let total: int64 = 0
    for i in 0..n:
        invariant -2147483648 * int64(i) <= total <= 2147483647 * int64(i)
        total += int64(values.get(i))
    return total

pure fn unrestricted(values: array[int64, N], n: int32) -> int64:
    requires 0 <= n <= N
    let total: int64 = 0
    for i in 0..n:
        total += values.get(i)
    return total

# Observable writes make this a scan. The controls also print every completed write.
fn prefix(values: array[int64, N], n: int32, output: array[int64, N], trace: bool) -> int64:
    requires 0 <= n <= N
    let total: int64 = 0
    for i in 0..n:
        total += values.get(i)
        output.set(i, total)
        if trace:
            print(output.get(i))
    return total

fn main() -> None:
    let args = env.args()
    let kind = args.get(0)
    let rounds = int32(args.get(1))
    let values = array[int32, N].default()
    let wide = array[int64, N].default()
    let output = array[int64, N].default()
    let n = N
    if rounds == 0:
        # Untimed controls take the exact sequence from the command line.
        n := int32(args.len()) - 2
        for i in 0..n:
            let value = int64(args.get(int64(i) + 2))
            wide.set(i, value)
            if kind == 'count' or kind == 'bounded':
                values.set(i, int32(value))
    else:
        let seed = int64(args.get(2))
        for i in 0..N:
            seed := (seed * 1103515245 + 12345) % 2147483648
            let value = seed % 1000
            wide.set(i, value)
            values.set(i, int32(value))

    let checksum: int64 = 0
    for r in 0..(rounds == 0 ? 1 : rounds):
        if rounds > 0:
            # Change one element so the repeated reduction cannot be hoisted.
            values.set(0, r % 1000)
            wide.set(0, int64(r % 1000))
        let result: int64 = 0
        if kind == 'count':
            result := count(values, n)
        else if kind == 'bounded':
            result := bounded(values, n)
        else if kind == 'unrestricted':
            result := unrestricted(wide, n)
        else:
            result := prefix(wide, n, output, rounds == 0)
        checksum += result
    print(checksum)
