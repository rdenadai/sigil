# Junctions

fn any_positive(values: any[int32]) -> bool:
    return values > 0

fn all_positive(values: all[int32]) -> bool:
    return values > 0

fn increment(value: int32) -> int32:
    return value + 1

class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

class Box:
    pub inner: Counter = Counter(0)

fn main() -> None:
    let candidates: any[int32] = any(1, -2, 3)
    let requirements: all[int32] = all(1, 2, 3)
    let mixed: any[int32, string] = any(1, 'x')
    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    let empty: any[int32] = any()
    let sums: any[int32] = any(1, 2) + any(10, 20)
    let raised: any[int32] = increment(any(1, 2))
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.current()
    let groups: any[list[int32]] = any([1, 2], [3, 4])
    let nested_counters: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))

    print(any_positive(candidates))  # true
    let failing_requirements: all[int32] = all(1, -2, 3)
    print(all_positive(failing_requirements))  # false
    print(all_positive(requirements))  # true
    if candidates > 0:
        print(candidates)  # any(1, 3)
    if failing_requirements > 0:
        print(failing_requirements)
    else:
        print(failing_requirements)  # all(-2)

    print(candidates)  # any(1, -2, 3): unchanged
    print(requirements)  # all(1, 2, 3)
    print(mixed)  # any(1, 'x')
    print(nested)  # any(all(1, 2), 3)
    print(empty)  # any()
    print(sums)  # any(11, 21, 12, 22)
    print(raised)  # any(2, 3)
    print(values)  # any(1, 2)
    let maybe: Option[any[int32]] = counters.current()
    print(maybe ?? any(0))  # any(1, 2)
    let total: int64 = 200
    print(total == any(100, 200))  # any(false, true): the literals are int64 here
    counters.value += 1
    print(counters.current())  # any(2, 3)
    counters.value **= 2
    print(counters.current())  # any(4, 9)
    print(groups.get(0))  # any(1, 3)
    print(nested_counters.current())  # any(all(1, 2), 3)
    nested_counters.value := 5
    print(nested_counters.current())  # any(all(5, 5), 5)
    let counter_values: any[int32] = any(1, 2)
    print(counter_values++)  # any(1, 2)
    print(counter_values)  # any(2, 3)
    let boxes: any[Box] = any(Box(), Box())
    boxes.inner.value := 9
    print(boxes.inner.current())  # any(9, 9)
    print(increment(nested))  # any(all(2, 3), 4)
    let narrow_lists: all[list[int32]] = all([1, 2], [3])
    let widened_lists: any[all[list[int64]]] = any(narrow_lists)
    print(widened_lists.get(0))  # any(all(1, 3))
    let pairs: any[tuple[int32, string]] = any((1, 'x'), (2, 'y'))
    print(pairs)  # any((1, 'x'), (2, 'y'))
    let span: range[int32] = 1..=2
    let spans: any[range[int32]] = any(span)
    print(spans == spans)  # any(true)
    let small_span: range[int8] = int8(1)..=int8(2)
    let small_spans: any[range[int8]] = any(small_span)
    print(small_spans == small_spans)  # any(true)
    let byte_span: range[byte] = byte(254)..=byte(255)
    let byte_spans: any[range[byte]] = any(byte_span)
    print(byte_spans == byte_spans)  # any(true)
    let wide_start: int64 = int64(2147483647) + int64(1)
    let wide_span: range[int64] = wide_start..=wide_start + int64(1)
    let wide_spans: any[range[int64]] = any(wide_span)
    print(wide_spans == wide_spans)  # any(true)
    let operation: Callable[int32, int32] = increment
    let functions: any[Callable[int32, int32]] = any(operation)
    print(functions(4))  # any(5)
