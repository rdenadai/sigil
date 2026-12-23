import sys
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_releases_owned_member_when_constructing_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Item:
    name: string = ''

fn make_name() -> string:
    return `name`

fn main() -> None:
    let items: any[Item] = any(Item())
    let names: any[string] = any(items.name := make_name())
    print(names)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('name')\n"


@E2E_SKIP
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="LeakSanitizer requires Linux")
@pytest.mark.parametrize(
    ("source", "expected_output"),
    [
        (
            """fn main() -> None:
    let some: Option[int32] = int32(2)
    let first: tuple[Option[int32], string] = (some, 'x')
    let narrow: all[tuple[Option[int32], string]] = all(first)
    let widened: any[all[tuple[Option[complex], string]]] = any(narrow)
    let expected_some: Option[complex] = complex(2.0, 0.0)
    let label: string = 'x'
    let expected: tuple[Option[complex], string] = (expected_some, label)
    let reference: all[tuple[Option[complex], string]] = all(expected)
    let other: any[all[tuple[Option[complex], string]]] = any(reference)
    print(widened == other)
""",
            "any(all(true))\n",
        ),
        (
            """let option: Option[complex] = complex(2.0, 0.0)
let label: string = 'x'
let expected: tuple[Option[complex], string] = (option, label)

fn main() -> None:
    expected := (None, 'y')
    label := 'z'
    print(true)
""",
            "true\n",
        ),
        (
            """fn main() -> None:
    let ok: Result[int32, string] = Ok(int32(2))
    let err: Result[int32, string] = Err('bad')
    let narrow: all[list[Result[int32, string]]] = all([ok], [err])
    let widened: any[all[list[Result[int64, string]]]] = any(narrow)
    let expected_ok: Result[int64, string] = Ok(int64(2))
    let expected_err: Result[int64, string] = Err('bad')
    let reference: all[Result[int64, string]] = all(expected_ok, expected_err)
    let other: any[all[Result[int64, string]]] = any(reference)
    print(widened.get(0) == other)
""",
            "any(all(true, false, false, true))\n",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

fn double(value: int32) -> int32:
    return value * 2

let actions: any[Callable[int32, int32]] = any(increment)

fn replace() -> int32:
    actions := any(double)
    return 5

fn main() -> None:
    print(actions(replace()))
    print(actions(5))
""",
            "any(6)\nany(10)\n",
            id="callable-receiver-replaced",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 0

fn main() -> None:
    let counters: any[Box] = any(Box())
    counters.value += 1
    print(counters.value)
""",
            "any(1)\n",
            id="discarded-compound-field-write",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 0

let counters: any[Box] = any(Box())
counters.value += 1

fn main() -> None:
    print(counters.value)
""",
            "any(1)\n",
            id="discarded-module-compound-field-write",
        ),
        pytest.param(
            """fn main() -> None:
    let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    let copied: tuple[complex, string] = original
    print(true)
""",
            "true\n",
            id="borrowed-tuple-complex-string-copy",
        ),
        pytest.param(
            """fn identity(value: tuple[complex, string]) -> tuple[complex, string]:
    return value

fn main() -> None:
    let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    let returned: tuple[complex, string] = identity(original)
    print(true)
""",
            "true\n",
            id="borrowed-tuple-complex-string-return",
        ),
        pytest.param(
            """fn main() -> None:
    let original: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    print(true)
""",
            "true\n",
            id="literal-tuple-complex-string",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let values: any[tuple[complex, string]] = any(make_pair())
    print(values)
""",
            "any((1+0i, 'one'))\n",
            id="junction-consumes-owned-tuple-temporary",
        ),
        pytest.param(
            """fn main() -> None:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    let values: any[tuple[complex, string]] = any(pair)
    print(values)
""",
            "any((1+0i, 'one'))\n",
            id="junction-borrows-tuple-with-complex",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(pair: tuple[complex, string], amount: int32) -> int32:
    return amount

fn main() -> None:
    print(take(make_pair(), any(1, 2)))
""",
            "any(1, 2)\n",
            id="distributed-call-consumes-owned-tuple",
        ),
        pytest.param(
            """class Worker:
    pub fn take(self, pair: tuple[complex, string], amount: int32) -> int32:
        return amount

fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let workers: any[Worker] = any(Worker())
    print(workers.take(make_pair(), 1))
""",
            "any(1)\n",
            id="distributed-method-consumes-owned-tuple",
        ),
        pytest.param(
            """fn take(pair: tuple[complex, string], amount: int32) -> int32:
    return amount

fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let actions = any(take)
    print(actions(make_pair(), 1))
""",
            "any(1)\n",
            id="callable-junction-consumes-owned-tuple",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 1

let boxes: any[Box] = any(Box())
let projected: any[int32] = boxes.value

fn main() -> None:
    projected := any(2)
    print(projected)
""",
            "any(2)\n",
            id="global-junction-projection-reassignment",
        ),
        pytest.param(
            """class Box:
    pub value: int32 = 1

fn take(values: any[int32]) -> None:
    print(values)
    return None

fn main() -> None:
    let boxes: any[Box] = any(Box())
    take(boxes.value)
""",
            "any(1)\n",
            id="call-consumes-owned-junction-projection",
        ),
        pytest.param(
            """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 1

fn main() -> None:
    let source: HasValue = Box()
    let first: any[HasValue] = any(source)
    let second: any[HasValue] = any(source)
    let values: set[any[HasValue]] = {first}
    print(values.contains(second))
""",
            "true\n",
            id="class-protocol-snapshot-identity",
        ),
        pytest.param(
            """protocol HasValue:
    value: int32

record Box:
    value: int32

fn main() -> None:
    let source: HasValue = Box { value: 1 }
    let first: any[HasValue] = any(source)
    let second: any[HasValue] = any(source)
    let values: set[any[HasValue]] = {first}
    print(values.contains(second))
""",
            "true\n",
            id="record-protocol-snapshot-identity",
        ),
        pytest.param(
            """protocol Adder:
    fn add(self, amount: int32) -> int32

class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Adder = Counter()
    print(counter.add(any(all(1, 2), all(3, 4))))
""",
            "any(all(2, 3), all(4, 5))\n",
            id="scalar-method-nested-junction-arguments",
        ),
        pytest.param(
            """class Box:
    pub pair: tuple[complex, string]

    fn new(pair: tuple[complex, string]) -> Box:
        self.pair = pair
        return self

fn main() -> None:
    let box: Box = Box((complex(1.0, 0.0), 'one'))
    print(true)
""",
            "true\n",
            id="class-field-complex-tuple-ownership",
        ),
        pytest.param(
            """class Box:
    pub result: Result[complex, string]

    fn new(result: Result[complex, string]) -> Box:
        self.result = result
        return self

fn main() -> None:
    let box: Box = Box(Ok(complex(1.0, 0.0)))
    print(true)
""",
            "true\n",
            id="class-field-complex-result-ownership",
        ),
        pytest.param(
            """class Box:
    pub result: Result[complex, string]

    fn new(result: Result[complex, string]) -> Box:
        self.result = result
        return self

fn main() -> None:
    let box: Box = Box(Err('bad'))
    print(true)
""",
            "true\n",
            id="class-field-complex-result-error-ownership",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(value: tuple[tuple[complex, string]]) -> bool:
    return true

fn main() -> None:
    print(take((make_pair(),)))
""",
            "true\n",
            id="aggregate-consumes-owned-nested-complex-tuple",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(value: Result[tuple[complex, string], int32]) -> bool:
    return true

fn main() -> None:
    print(take(Ok(make_pair())))
""",
            "true\n",
            id="result-consumes-owned-nested-complex-tuple",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(value: tuple[tuple[complex, string], string]) -> bool:
    return true

fn main() -> None:
    print(take((make_pair(), 'tail')))
""",
            "true\n",
            id="aggregate-releases-only-untracked-members",
        ),
        pytest.param(
            """fn wrap(value: int32) -> all[int32]:
    return all(value)

fn main() -> None:
    let operation: Callable[int32, all[int32]] = wrap
    let actions: any[Callable[int32, all[int32]]] = any(operation)
    print(actions(1))
""",
            "any(all(1))\n",
            id="callable-junction-returns-managed-junction",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    let outer: tuple[tuple[complex, string]] = (make_pair(),)
    print(true)
""",
            "true\n",
            id="declaration-consumes-owned-nested-complex-tuple",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    return (complex(1.0, 0.0), 'one')

fn main() -> None:
    let pair: tuple[complex, string] = make_pair()
    print(true)
""",
            "true\n",
            id="direct-complex-tuple-return-releases-literal",
        ),
        pytest.param(
            """fn make_result() -> Result[complex, string]:
    return Err('bad')

fn main() -> None:
    let result: Result[complex, string] = make_result()
    print(true)
""",
            "true\n",
            id="direct-complex-result-return-releases-literal",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn take(pair: tuple[complex, string]) -> bool:
    return true

fn main() -> None:
    print(take(make_pair()))
""",
            "true\n",
            id="ordinary-call-consumes-owned-complex-tuple-once",
        ),
        pytest.param(
            """fn make_pair() -> tuple[complex, string]:
    let pair: tuple[complex, string] = (complex(1.0, 0.0), 'one')
    return pair

fn main() -> None:
    make_pair()
    print(true)
""",
            "true\n",
            id="discarded-owned-complex-tuple-call-once",
        ),
        pytest.param(
            """fn take(pair: tuple[complex]) -> bool:
    return true

fn main() -> None:
    print(take((complex(1.0, 0.0),)))
""",
            "true\n",
            id="single-complex-tuple-call-releases-copy",
        ),
        pytest.param(
            """fn make_result() -> Result[complex, string]:
    return Err('new')

class Box:
    pub result: Result[complex, string]

    fn new(result: Result[complex, string]) -> Box:
        self.result = result
        return self

fn main() -> None:
    let box: Box = Box(Err('old'))
    box.result := make_result()
    print(true)
""",
            "true\n",
            id="class-field-assignment-owns-complex-result-once",
        ),
        pytest.param(
            """fn main() -> None:
    let value: tuple[complex, string] = (complex(1.0, 0.0), 'a')
    value := (complex(2.0, 0.0), 'b')
    print(true)
""",
            "true\n",
            id="local-reassignment-releases-raw-complex-tuple",
        ),
        pytest.param(
            """class Box:
    pub value: tuple[complex, string] = (complex(1.0, 0.0), 'old')

    fn new(value: tuple[complex, string]) -> Box:
        self.value := value
        return self

fn main() -> None:
    let box: Box = Box((complex(2.0, 0.0), 'new'))
    print(true)
""",
            "true\n",
            id="class-complex-default-releases-raw-literal",
        ),
        pytest.param(
            """class Holder:
    pub values: any[int32] = any(1, 2)

fn main() -> None:
    let holder: Holder = Holder()
    print(holder.values++)
    print(holder.values)
""",
            "any(1, 2)\nany(2, 3)\n",
            id="class-field-postfix-without-extra-alias",
        ),
        pytest.param(
            """class Leaf:
    pub value: int32 = 7

class Inner:
    pub fn get(self) -> Leaf:
        return Leaf()

class Box:
    pub inner: Inner

    fn new(inner: Inner) -> Box:
        self.inner = inner
        return self

fn main() -> None:
    let box: Box = Box(Inner())
    print(box.inner.get().value)
""",
            "7\n",
            id="scalar-chain-releases-temporary-receiver",
        ),
        pytest.param(
            """class Leaf:
    pub value: int32 = 7

class Box:
    pub fn get(self) -> Leaf:
        return Leaf()

fn main() -> None:
    Box().get()
    print(true)
""",
            "true\n",
            id="discarded-scalar-temporary-method-result",
        ),
        pytest.param(
            """class Box:
    pub value: tuple[complex, string]

    fn new(value: tuple[complex, string]) -> Box:
        self.value = value
        return self

fn main() -> None:
    let boxes: any[Box] = any(Box((complex(0.0, 0.0), 'old')))
    boxes.value := (complex(1.0, 0.0), 'new')
    print(true)
""",
            "true\n",
            id="discarded-complex-junction-field-write",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

fn main() -> None:
    let actions: any[Callable[int32, int32]] = any(increment)
    print(actions[0](5))
""",
            "any(6)\n",
            id="indexed-callable-junction-releases-view",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

protocol HasActions:
    actions: any[Callable[int32, int32]]

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box: HasActions = Box()
    print(box.actions[int32(0)](5))
""",
            "any(6)\n",
            id="indexed-protocol-callable-field-releases-view",
        ),
        pytest.param(
            """fn increment(value: int32) -> int32:
    return value + 1

record Box:
    actions: any[Callable[int32, int32]]

fn main() -> None:
    let box = Box { actions: any(increment) }
    print(box.actions[int32(0)](5))
""",
            "any(6)\n",
            id="indexed-record-callable-field-releases-view",
        ),
        pytest.param(
            """fn identity[T](value: T) -> T:
    return value

fn wrap[T](value: T) -> T:
    let result: T = identity(value)
    return result

fn main() -> None:
    print(wrap[complex](complex(1.0, 2.0)))
""",
            "1+2i\n",
            id="generic-complex-result-does-not-leak",
        ),
        pytest.param(
            """class Box[T]:
    pub value: T

    fn new(value: T) -> Box[T]:
        self.value = value
        return self

fn main() -> None:
    let box: Box[int32] = Box[int32](7)
    print(box.value)
""",
            "7\n",
            id="generic-class-local-releases-owner",
        ),
        pytest.param(
            """protocol HasValue:
    value: int32

class Box:
    pub value: int32 = 7

fn main() -> None:
    let box: Box = Box()
    let values: any[HasValue] = any(box)
    print(values.value)
""",
            "any(7)\n",
            id="borrowed-class-to-protocol-junction-retains-once",
        ),
        pytest.param(
            """protocol HasName:
    fn name(self) -> string

class Box:
    pub fn name(self) -> string:
        return 'ok'

fn main() -> None:
    let values: any[HasName] = any(Box())
    print(values.name())
""",
            "any('ok')\n",
            id="protocol-junction-method-releases-owned-result",
        ),
        pytest.param(
            """protocol HasValue:
    fn value(self) -> complex

class Box:
    pub fn value(self) -> complex:
        return complex(1.0, 2.0)

fn main() -> None:
    let values: any[HasValue] = any(Box())
    print(values.value())
""",
            "any(1+2i)\n",
            id="protocol-junction-method-releases-complex-result",
        ),
        pytest.param(
            """protocol HasClone:
    value: int32
    fn clone(self) -> Self

class Box:
    pub value: int32 = 7

    pub fn clone(self) -> Box:
        return self

fn main() -> None:
    let values: any[HasClone] = any(Box())
    print(values.clone().value)
""",
            "any(7)\n",
            id="protocol-junction-method-retains-self-result",
        ),
    ],
)
def test_native_compiler_releases_managed_junction_payloads(
    tmp_path: Path, source: str, expected_output: str
) -> None:
    run_with_asan(tmp_path, source, expected_output)


@E2E_SKIP
def test_native_compiler_returns_owned_complex_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_value() -> complex:
    let value: complex = complex(5.0, 0.0)
    return value

fn main() -> None:
    let value: complex = make_value()
    print(value == complex(5.0, 0.0))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_returns_owned_option_complex_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_value() -> Option[complex]:
    let value: Option[complex] = complex(5.0, 0.0)
    return value

fn main() -> None:
    let value: Option[complex] = make_value()
    let expected: Option[complex] = complex(5.0, 0.0)
    print(value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@E2E_SKIP
def test_native_compiler_preserves_complex_return_through_finally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: complex = complex(5.0, 0.0)

fn make_complex() -> complex:
    return complex(5.0, 0.0)

fn make_value() -> Result[complex, string]:
    try:
        return Ok(make_complex())
    finally:
        print('finally')

fn main() -> None:
    let value: Result[complex, string] = make_value()
    let expected: Result[complex, string] = Ok(complex(5.0, 0.0))
    print(value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


@E2E_SKIP
def test_record_field_takes_over_a_junction_returned_by_a_method(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Holder:
    names: any[string]

class Source:
    n: int32 = 1

    pub fn names(self) -> any[string]:
        return any(`a{self.n}`, 'z')

fn show() -> None:
    let source = Source()
    let holder = Holder { names: source.names() }
    print(holder.names)

fn main() -> None:
    show()
    show()
""",
        "any('a1', 'z')\nany('a1', 'z')\n",
    )
