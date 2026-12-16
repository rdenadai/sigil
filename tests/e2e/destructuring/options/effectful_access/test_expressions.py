"""Optional methods in enclosing expressions for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_optional_method_effectful_function_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(pick())

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 3
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick():
            print(2)
            return resume 4
    print(present ?? 0)
    print(absent ?? 0)
""",
        "1\n13\n0\n",
    )


def test_optional_method_effectful_function_spread_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn arguments() -> tuple[string, int32] & {Choice}:
    return (`value {1}`, perform Choice.pick())

class Box:
    pub fn add(self, label: string, value: int32) -> int32:
        print(label)
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(...arguments())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 1
            let second: Option[int32] = resume 2
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "value 1\nvalue 1\n23\n",
    )


def test_optional_method_effect_inside_larger_expression(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return (value?.add(perform Choice.pick()) ?? 0) + 1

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


def test_optional_method_effect_inside_tuple_and_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn sum(first: int32, second: int32) -> int32:
    return first + second

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let (first, second) = (1, value?.add(perform Choice.pick()) ?? 0)
    return sum(first, (value?.add(perform Choice.pick()) ?? 0) + second)

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "25\n",
    )


def test_optional_method_effect_inside_comparison(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> bool & {Choice}:
    return (value?.add(perform Choice.pick()) ?? 0) > 10

fn main() -> None:
    let present: bool = handle choose(Box()):
        effect Choice.pick() => resume 2
    let absent: bool = handle choose(None):
        effect Choice.pick() => resume 2
    print(present)
    print(absent)
""",
        "true\nfalse\n",
    )


def test_short_circuit_skips_optional_method_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    return enabled and (value?.add(perform Choice.pick()) ?? 0) > 10

fn main() -> None:
    let skipped: bool = handle choose(Box(), false):
        effect Choice.pick():
            print(1)
            return resume 2
    let called: bool = handle choose(Box(), true):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""",
        "2\nfalse\ntrue\n",
    )


def test_or_short_circuit_skips_optional_method_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    return enabled or (value?.add(perform Choice.pick()) ?? 0) > 10

fn main() -> None:
    let skipped: bool = handle choose(Box(), true):
        effect Choice.pick():
            print(1)
            return resume 2
    let called: bool = handle choose(Box(), false):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""",
        "2\ntrue\ntrue\n",
    )


def test_short_circuit_binding_skips_optional_method_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    let result: bool = enabled and (value?.add(perform Choice.pick()) ?? 0) > 10
    return result

fn main() -> None:
    let skipped: bool = handle choose(Box(), false):
        effect Choice.pick():
            print(1)
            return resume 2
    let called: bool = handle choose(Box(), true):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""",
        "2\nfalse\ntrue\n",
    )


def test_or_short_circuit_binding_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    let result: bool = enabled or (value?.add(perform Choice.pick()) ?? 0) > 10
    return result

fn main() -> None:
    let skipped: bool = handle choose(Box(), true):
        effect Choice.pick():
            print(9)
            return resume 2
    let called: bool = handle choose(Box(), false):
        effect Choice.pick():
            let first: bool = resume 0
            print(first)
            return resume 2
    print(skipped)
    print(called)
""",
        "false\ntrue\ntrue\n",
    )


@pytest.mark.parametrize("binding", ["const result: bool =", "let result: bool = false\n    result :="])
def test_short_circuit_constant_and_assignment(tmp_path: Path, binding: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    BINDING enabled and (value?.add(perform Choice.pick()) ?? 0) > 10
    return result

fn main() -> None:
    let skipped: bool = handle choose(Box(), false):
        effect Choice.pick():
            print(1)
            return resume 2
    let called: bool = handle choose(Box(), true):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""".replace("BINDING", binding),
        "2\nfalse\ntrue\n",
    )


def test_short_circuit_assignment_preserves_original_value_until_complete(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn threshold(value: bool) -> int32:
    if value:
        return 100
    return 0

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    let result: bool = true
    result := enabled or (value?.add(perform Choice.pick()) ?? 0) > threshold(result)
    return result

fn main() -> None:
    let result: bool = handle choose(Box(), false):
        effect Choice.pick() => resume 2
    print(result)
""",
        "false\n",
    )


def test_short_circuit_with_effect_on_left(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    return (value?.add(perform Choice.pick()) ?? 0) > 10 and enabled

fn main() -> None:
    let result: bool = handle choose(Box(), true):
        effect Choice.pick() => resume 2
    print(result)
""",
        "true\n",
    )


def test_short_circuit_with_effects_on_both_sides(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> bool & {Choice}:
    return (value?.add(perform Choice.pick()) ?? 0) > 10 and (value?.add(perform Choice.pick()) ?? 0) > 10

fn main() -> None:
    let skipped: bool = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 0
    let called: bool = handle choose(Box()):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""",
        "1\n2\n2\nfalse\ntrue\n",
    )
