"""Optional method arguments across suspension for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_optional_method_effectful_argument_returns_managed_tuple(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn pair(self, value: int32) -> tuple[string, int32]:
        return (`value {value}`, value)

fn choose(value: Option[Box]) -> tuple[string, int32] & {Choice}:
    return value?.pair(perform Choice.pick()) ?? ('none', 0)

fn main() -> None:
    let result: tuple[string, int32] = handle choose(Box()):
        effect Choice.pick() => resume 3
    let (label, number) = result
    print(label)
    print(number)
""",
        "value 3\n3\n",
    )


def test_optional_method_managed_tuple_survives_resumes_and_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn pair(self, value: int32) -> tuple[string, int32]:
        return (`value {value}`, value)

fn choose(value: Option[Box]) -> tuple[string, int32] & {Choice}:
    return value?.pair(perform Choice.pick()) ?? ('none', 0)

fn main() -> None:
    let result: tuple[string, int32] = handle choose(Box()):
        effect Choice.pick():
            let first: tuple[string, int32] = resume 1
            let second: tuple[string, int32] = resume 2
            return second
    let (label, number) = result
    print(label)
    print(number)
    let aborted: tuple[string, int32] = handle choose(Box()):
        effect Choice.pick():
            abort (`abort {3}`, 3)
    let (abort_label, abort_number) = aborted
    print(abort_label)
    print(abort_number)
""",
        "value 2\n2\nabort 3\n3\n",
    )


def test_optional_method_effectful_argument_returns_class(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class ResultBox:
    value: string
    fn new(value: string):
        self.value = value

class Box:
    pub fn make(self, value: int32) -> ResultBox:
        return ResultBox(`value {value}`)

fn choose(value: Option[Box]) -> Option[ResultBox] & {Choice}:
    return value?.make(perform Choice.pick())

fn main() -> None:
    let result: Option[ResultBox] = handle choose(Box()):
        effect Choice.pick() => resume 3
    print(result?.value ?? 'none')
    let absent: Option[ResultBox] = handle choose(None):
        effect Choice.pick() => resume 4
    print(absent?.value ?? 'none')
""",
        "value 3\nnone\n",
    )


def test_optional_method_managed_list_argument_survives_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, values: list[int32], value: int32) -> int32:
        return values.get(0) + value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add([10], perform Choice.pick()) ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "23\n",
    )


def test_optional_method_managed_tuple_argument_is_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[string, int32]:
    return (`value {1}`, 10)

class Box:
    pub fn add(self, pair: tuple[string, int32], value: int32) -> int32:
        let (label, number) = pair
        print(label)
        return number + value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(arguments(), perform Choice.pick()) ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => abort 7
    print(result)
""",
        "7\n",
    )


def test_optional_method_record_argument_survives_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Config:
    host: string
    port: int32

class Box:
    pub fn add(self, config: Config, value: int32) -> int32:
        print(config.host)
        return config.port + value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(Config { host: `host {1}`, port: 10 }, perform Choice.pick()) ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "host 1\nhost 1\n23\n",
    )


def test_optional_method_record_argument_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Config:
    host: string
    port: int32

class Box:
    pub fn add(self, config: Config, value: int32) -> int32:
        return config.port + value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(Config { host: `host {1}`, port: 10 }, perform Choice.pick()) ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => abort 7
    print(result)
""",
        "7\n",
    )


def test_optional_method_with_multiple_arguments_and_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, first: int32, second: int32) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(10, perform Choice.pick())

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick() => resume 2
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick():
            print('unexpected')
            return resume 2
    print(present ?? 0)
    print(absent ?? 0)
""",
        "12\n0\n",
    )


def test_optional_method_with_two_effectful_arguments(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn subtract(self, first: int32, second: int32) -> int32:
        return first - second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.subtract(perform Choice.pick(1), perform Choice.pick(2))

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            return resume value * 10
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick(value):
            print('unexpected')
            return resume value
    print(present ?? 0)
    print(absent ?? 0)
""",
        "1\n2\n-10\n0\n",
    )


def test_optional_method_argument_contains_effectful_expression(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(1 + perform Choice.pick())

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick() => resume 2
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick():
            print('unexpected')
            return resume 2
    print(present ?? 0)
    print(absent ?? 0)
""",
        "13\n0\n",
    )


def test_optional_method_effect_preserves_argument_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn mark(value: int32) -> int32:
    print(value)
    return value

class Box:
    pub fn add(self, first: int32, second: int32, third: int32) -> int32:
        return first + second + third

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(mark(1), perform Choice.pick(), mark(3))

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(2)
            return resume 2
    print(result ?? 0)
""",
        "1\n2\n3\n6\n",
    )


def test_optional_method_named_arguments_with_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn mark(value: int32) -> int32:
    print(value)
    return value

class Box:
    pub fn subtract(self, first: int32, second: int32) -> int32:
        return first - second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.subtract(second=mark(2), first=perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 10
    print(result ?? 0)
""",
        "2\n1\n8\n",
    )


def test_optional_method_argument_order_across_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn mark(value: int32) -> int32:
    print(value)
    return value

class Box:
    pub fn add(self, first: int32, second: int32, third: int32) -> int32:
        return first + second + third

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(mark(1), perform Choice.pick(), mark(3))

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 2
            let second: Option[int32] = resume 4
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "1\n3\n3\n14\n",
    )


def test_optional_method_managed_argument_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn show(self, label: string, value: int32) -> int32:
        print(label)
        return value

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.show(`label {1}`, perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 2
            let second: Option[int32] = resume 3
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "label 1\nlabel 1\n5\n",
    )


def test_optional_method_managed_argument_is_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn show(self, label: string, value: int32) -> int32:
        print(label)
        return value

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.show(`label {1}`, perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            abort None
    print(result ?? 0)
""",
        "0\n",
    )
