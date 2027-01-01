from std.data.collections import LruCache, PriorityQueue

fn run() -> Result[None, PipelineError]:
    let queue = PriorityQueue[int32]([2, 1])
    let cache = LruCache[string, int32](2)
    let a = reversed(queue)
    let b = queue |> reversed
    for x in reversed(queue):
        print(x)
    let c = reversed(cache)
    let d = cache |> reversed
    for entry in reversed(cache):
        print(entry)
    return Ok(None)

fn main() -> None:
    print(run())
