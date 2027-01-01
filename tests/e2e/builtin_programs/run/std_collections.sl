from std.data.collections import Deque, LruCache, MultiMap, PersistentMap, PersistentSet, PersistentVector, PriorityQueue, SortedMap, SortedSet

effect Log:
    fn write(text: string) -> None:
        ...

class Loud:
    pub fn to_string(self) -> string & {Log}:
        perform Log.write('loud')
        return 'loud'

class Quiet:
    number: int32 = 1

fn run() -> Result[None, PipelineError]:
    let queue = Deque[int32]([3, 1, 2])
    let words = SortedSet[string]({'b', 'a'})
    let names = SortedMap[int32, string]({2: 'two', 1: 'one'})
    let ranked = PriorityQueue[int32]([3, 1, 2])
    let cache = LruCache[string, int32](2)
    cache.set('x', 1)
    print(queue, words, names, ranked, cache)
    print([queue])
    print(Deque[int32](), SortedMap[int32, int32](), SortedSet[int32]())
    print(try to_list(reversed(queue)), try to_list(reversed(words)))
    for entry in reversed(names):
        print(entry.key, entry.value)
    let big = SortedSet[int32]()
    for index in range(500):
        big.add(index * 7 % 500)
    let backwards = try to_list(reversed(big))
    print(backwards == try to_list(range(499, -1, -1)))
    print(try sum(queue), try min(words), try max(big), try some(queue, lambda value => value > 2))
    print(Deque[Quiet]([Quiet()]), Deque[Loud]([Loud()]))
    let loud = SortedMap[int32, Loud]()
    loud.set(1, Loud())
    print(loud)
    let functions = Deque[Callable[int32, int32]]()
    functions.append(lambda value => value)
    print(len(functions))
    for value in reversed(queue):
        queue.append(value)
    return Ok(None)

fn main() -> None:
    match run():
        Ok(_) => print('done')
        Err(problem) => print(problem.code)
    print_persistent()

fn print_persistent() -> None:
    let inner = PersistentVector([1])
    print(PersistentVector([inner, PersistentVector[int32]([])]))
    print(PersistentVector[int32]([]), PersistentSet[int32]({}), PersistentMap[string, int32]({}), MultiMap[string, int32]())
    print(PersistentMap({'a': PersistentSet({2})}), [Deque[int32]([4])], {'q': SortedSet[int32]()})
