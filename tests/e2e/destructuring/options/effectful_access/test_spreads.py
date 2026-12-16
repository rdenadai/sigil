"""Effectful tuple spreads in optional method arguments for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("argument", ["...(2,)", "2", "first=2"])
def test_optional_method_default_reads_coerced_argument(tmp_path: Path, argument: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
class Box:
    pub fn add(self, first: Option[int32], second: int32 = (first ?? 0) + perform Choice.pick()) -> int32:
        return second
fn choose(box: Option[Box]) -> int32 & {Choice}:
    return box?.add(ARGUMENT) ?? 0
fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
    print(result)
""".replace("ARGUMENT", argument),
        "5\n",
    )


def test_optional_method_initializer_reads_outer_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
class Box:
    pub fn update(self, value: int32) -> Box:
        return self
fn choose(box: Option[Box]) -> Option[Box] & {Choice}:
    if true:
        let box = box?.update(...(perform Choice.pick(),))
        return box
    return None
fn main() -> None:
    let result: Option[Box] = handle choose(Box()):
        effect Choice.pick():
            print('performed')
            return resume 2
""",
        "performed\n",
    )


def test_optional_method_spread_effect_runs_only_for_present_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...(perform Choice.pick(),))

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print('performed')
            return resume 1
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick():
            print('performed')
            return resume 2
    print(present ?? 0)
    print(absent ?? 0)
""",
        "performed\n11\n0\n",
    )


def test_optional_method_spread_preserves_arguments_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, label: string, left: int32, right: int32, last: int32) -> int32:
        print(label)
        return left + right + last

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(`label {1}`, ...(perform Choice.pick(), 10), 100)

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 1
            let second: Option[int32] = resume 2
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "label 1\nlabel 1\n223\n",
    )


def test_optional_method_effectful_spread_releases_prefix_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, label: string, value: int32) -> int32:
        print(label)
        return value

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...(`label {1}`, perform Choice.pick()))

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            abort 7
    print(result ?? 0)
""",
        "7\n",
    )


def test_optional_method_pure_spread_before_effect_preserves_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[int32, int32]:
    print(1)
    return (2, 3)

class Box:
    pub fn add(self, first: int32, second: int32, third: int32) -> int32:
        return first + second + third

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...arguments(), perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(4)
            return resume 5
    print(result ?? 0)
""",
        "1\n4\n10\n",
    )


def test_optional_method_spread_after_effect_runs_for_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[int32, int32]:
    print(9)
    return (10, 100)

class Box:
    pub fn add(self, first: int32, second: int32, third: int32) -> int32:
        return first + second + third

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick(), ...arguments())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 1
            let second: Option[int32] = resume 2
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "9\n9\n223\n",
    )


def test_optional_method_empty_spread_before_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[]:
    print(1)
    return ()

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...arguments(), perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(2)
            return resume 3
    print(result ?? 0)
""",
        "1\n2\n13\n",
    )


def test_optional_method_effectful_spread_feeds_coalesce(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(...(perform Choice.pick(),)) ?? 99

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick():
            return resume 3
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            return resume 4
    print(present)
    print(absent)
""",
        "13\n99\n",
    )


def test_optional_method_effectful_spread_with_effectful_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn fallback() -> int32:
        ...

class Box:
    pub fn select(self, value: int32) -> Option[int32]:
        if value == 0:
            return None
        return value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.select(...(perform Choice.pick(),)) ?? perform Choice.fallback()

fn main() -> None:
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            print(1)
            return resume 1
        effect Choice.fallback():
            print(2)
            return resume 20
    let empty: int32 = handle choose(Box()):
        effect Choice.pick():
            print(3)
            return resume 0
        effect Choice.fallback():
            print(4)
            return resume 40
    let present: int32 = handle choose(Box()):
        effect Choice.pick():
            print(5)
            return resume 6
        effect Choice.fallback():
            print(7)
            return resume 70
    print(absent)
    print(empty)
    print(present)
""",
        "2\n3\n4\n5\n20\n40\n6\n",
    )


def test_optional_method_spread_with_nested_fallback_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn fallback() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(...(perform Choice.pick(),)) ?? (perform Choice.fallback() + 1)

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick() => resume 5
        effect Choice.fallback() => resume 20
    print(result)
""",
        "21\n",
    )


def test_optional_method_spread_coalesce_managed_result_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, value: int32) -> string:
        return `value {value}`

fn choose(value: Option[Box]) -> string & {Choice}:
    return value?.label(...(perform Choice.pick(),)) ?? `fallback {9}`

fn main() -> None:
    let result: string = handle choose(Box()):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            return second
    print(result)
    let absent: string = handle choose(None):
        effect Choice.pick() => resume 3
    print(absent)
""",
        "value 1\nvalue 2\nfallback 9\n",
    )


def test_optional_method_effectful_spread_can_be_bound(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result: Option[int32] = value?.add(...(perform Choice.pick(),))
    return (result ?? 0) + 1

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 4
    print(present)
    print(absent)
""",
        "14\n1\n",
    )


def test_optional_method_bound_managed_value_survives_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, value: int32) -> string:
        return `value {value}`

fn choose(value: Option[Box]) -> string & {Choice}:
    let result: Option[string] = value?.label(...(perform Choice.pick(),))
    return result ?? `fallback {9}`

fn main() -> None:
    let result: string = handle choose(Box()):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            return second
    print(result)
    let absent: string = handle choose(None):
        effect Choice.pick() => resume 3
    print(absent)
""",
        "value 1\nvalue 2\nfallback 9\n",
    )


def test_optional_method_effectful_spread_coalesce_can_be_bound(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result: int32 = value?.add(...(perform Choice.pick(),)) ?? 99
    return result + 1

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 4
    print(present)
    print(absent)
""",
        "14\n100\n",
    )


def test_optional_method_bound_managed_prefix_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, text: string, value: int32) -> string:
        return text

fn choose(value: Option[Box]) -> string & {Choice}:
    let result: Option[string] = value?.label(...(`value {1}`, perform Choice.pick()))
    return result ?? `fallback {9}`

fn main() -> None:
    let result: string = handle choose(Box()):
        effect Choice.pick():
            abort `aborted {7}`
    print(result)
""",
        "aborted 7\n",
    )


def test_optional_method_binding_with_effectful_coalesce_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn fallback() -> int32:
        ...

class Box:
    pub fn select(self, value: int32) -> Option[int32]:
        if value == 0:
            return None
        return value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result: int32 = value?.select(...(perform Choice.pick(),)) ?? perform Choice.fallback()
    return result + 1

fn main() -> None:
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 5
        effect Choice.fallback() => resume 10
    let empty: int32 = handle choose(Box()):
        effect Choice.pick() => resume 0
        effect Choice.fallback() => resume 20
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
        effect Choice.fallback() => resume 30
    print(absent)
    print(empty)
    print(present)
""",
        "11\n21\n4\n",
    )


def test_optional_method_effectful_spread_can_be_assigned(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result: Option[int32] = 42
    result := value?.add(...(perform Choice.pick(),))
    return (result ?? 0) + 1

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 4
    print(present)
    print(absent)
""",
        "14\n1\n",
    )


def test_optional_method_member_assignment_preserves_value_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: Option[string] = 'original'
    pub fn label(self, value: int32) -> string:
        return `value {value}`

fn choose(box: Box, value: Option[Box]) -> string & {Choice}:
    try:
        box.value := value?.label(...(perform Choice.pick(),))
        return box.value ?? 'none'
    finally:
        print(box.value ?? 'none')

fn main() -> None:
    let result: string = handle choose(Box(), Box()):
        effect Choice.pick():
            abort `abort {1}`
    print(result)
""",
        "original\nabort 1\n",
    )


def test_optional_method_member_assignment_survives_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: Option[string] = 'original'
    pub fn label(self, value: int32) -> string:
        return `value {value}`

fn choose(box: Box, value: Option[Box]) -> string & {Choice}:
    box.value := value?.label(...(perform Choice.pick(),))
    return box.value ?? 'none'

fn main() -> None:
    let box = Box()
    let result: string = handle choose(box, Box()):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            return second
    print(result)
    print(box.value ?? 'none')
""",
        "value 1\nvalue 2\nvalue 2\n",
    )


def test_optional_effectful_method_with_effectful_spread_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32 & {Choice}:
        return value + perform Choice.pick(2)

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(...(perform Choice.pick(1),)) ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            return resume value + 1
    print(result)
""",
        "1\n2\n5\n",
    )


def test_optional_method_managed_spread_is_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[string]:
    return (`label {1}`,)

class Box:
    pub fn add(self, label: string, value: int32) -> int32:
        print(label)
        return value

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...arguments(), perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            abort 7
    print(result ?? 0)
""",
        "7\n",
    )


def test_optional_method_managed_spread_survives_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[string]:
    return (`label {1}`,)

class Box:
    pub fn add(self, label: string, value: int32) -> int32:
        print(label)
        return value

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...arguments(), perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 1
            let second: Option[int32] = resume 2
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "label 1\nlabel 1\n3\n",
    )
