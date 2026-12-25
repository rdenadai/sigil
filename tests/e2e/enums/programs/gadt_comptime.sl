# A comptime value of an enum with a variant for a worker, which this type cannot have. For docs/examples/03-advanced/15h-gadts.sl.

import std.concurrent.worker as worker
enum L[T]:
    One { value: T }
    Wait { task: worker.Worker[int64] } -> L[string]
pure fn build(n: int64) -> L[int64]:
    return L.One { value: n + 1 }
const BUILT = comptime build(3)
fn main() -> None:
    print(BUILT)
    print(BUILT.clone())
