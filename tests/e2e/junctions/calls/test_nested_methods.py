from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_calls_methods_through_chained_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 7

class Box:
    pub fn make(self) -> Counter:
        return Counter()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    print(boxes.make().current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_calls_methods_through_nested_junction_fields_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

class Box:
    pub counters: any[Counter] = any(Counter(), Counter())

class Outer:
    pub box: Box = Box()

fn amount() -> int32:
    print('argument')
    return 5

fn main() -> None:
    let outers: any[Outer] = any(Outer(), Outer())
    print(outers.box.counters.add(amount()))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "argument\nany(any(6, 6), any(6, 6))\n"


@E2E_SKIP
def test_native_compiler_calls_methods_on_nested_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2), 3)\n"


@E2E_SKIP
def test_native_compiler_evaluates_nested_method_argument_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32) -> int32:
        return self.value + amount

fn amount() -> int32:
    print('arg')
    return 10

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    let result: any[all[int32], int32] = nested.add(amount())
    print(result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "arg\nany(all(11, 12), 13)\n"


@E2E_SKIP
def test_native_compiler_calls_nested_methods_with_named_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn combine(self, left: int32, right: int32) -> int32:
        return self.value + left * 10 + right

fn left() -> int32:
    print('left')
    return 4

fn right() -> int32:
    print('right')
    return 5

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.combine(right=right(), left=left()))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "right\nleft\nany(all(46, 47), 48)\n"


@E2E_SKIP
def test_native_compiler_binds_named_arguments_for_each_nested_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, left: int32, right: int32) -> int32:
        return left * 10 + right

class Second:
    pub fn combine(self, right: int32, left: int32) -> int32:
        return left * 10 + right

fn main() -> None:
    let nested: any[all[First, Second], First] = any(all(First(), Second()), First())
    print(nested.combine(right=2, left=1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(12, 12), 12)\n"


@E2E_SKIP
def test_native_compiler_binds_distributed_named_arguments_for_nested_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, left: int32, right: int32) -> int32:
        return left * 10 + right

class Second:
    pub fn combine(self, right: int32, left: int32) -> int32:
        return left * 10 + right

fn main() -> None:
    let nested: any[all[First, Second]] = any(all(First(), Second()))
    print(nested.combine(right=any(2, 3), left=any(1, 4)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(12, 12), all(42, 42), all(13, 13), all(43, 43))\n"


@E2E_SKIP
def test_native_compiler_binds_nested_defaults_by_parameter_name(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, left: int32 = 1, right: int32 = 5) -> int32:
        return left * 10 + right

class Second:
    pub fn combine(self, right: int32 = 5, left: int32 = 1) -> int32:
        return left * 10 + right

fn main() -> None:
    let nested: any[all[First, Second]] = any(all(First(), Second()))
    print(nested.combine(left=2))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(25, 25))\n"


@E2E_SKIP
def test_native_compiler_calls_methods_through_multiple_nested_levels(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let nested: any[all[any[Counter]], Counter] = any(all(any(Counter(1), Counter(2))), Counter(3))
    print(nested.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(any(1, 2)), 3)\n"


@E2E_SKIP
def test_native_compiler_owns_nested_method_results_and_preserves_empty_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Label:
    value: string = ''

    fn new(value: string) -> Label:
        self.value := value
        return self

    pub fn name(self, suffix: string) -> string:
        print(suffix)
        return self.value

fn main() -> None:
    let nested: any[all[Label], Label] = any(all(Label('one'), Label('two')), Label('three'))
    let labels: any[all[string], string] = nested.name('!')
    print(labels)
    let empty: any[all[Label]] = any(all())
    print(empty.name('?'))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "!\n!\n!\nany(all('one', 'two'), 'three')\nany(all())\n"


@E2E_SKIP
def test_native_compiler_evaluates_nested_method_default_once_for_empty_result(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn default_amount() -> int32:
    print('default')
    return 10

class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32 = default_amount()) -> int32:
        return self.value + amount

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.add())
    let empty: any[all[Counter]] = any(all())
    print(empty.add())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "default\nany(all(11, 12), 13)\ndefault\nany(all())\n"


@E2E_SKIP
def test_native_compiler_distributes_junction_argument_through_nested_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32) -> int32:
        return self.value + amount

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.add(any(10, 20)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(11, 12), all(21, 22), 13, 23)\n"


@E2E_SKIP
def test_native_compiler_preserves_cartesian_order_for_nested_method_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, left: int32, right: int32) -> int32:
        return self.value + left + right

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    print(nested.add(any(10, 20), all(100, 200)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "any(all(111, 112), all(211, 212), all(121, 122), all(221, 222), "
        "113, 213, 123, 223)\n"
    )


@E2E_SKIP
def test_native_compiler_preserves_scalar_method_nested_argument_modes(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Adder:
    fn add(self, amount: int32) -> int32

class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Adder = Counter()
    print(counter.add(any(all(1, 2), all(3, 4))))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2, 3), all(4, 5))\n"


@E2E_SKIP
def test_native_compiler_preserves_nested_method_argument_mode_on_junction_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counters: any[Counter] = any(Counter())
    print(counters.add(all(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(2, 3))\n"
