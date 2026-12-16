"""Defaults in effectful optional method calls for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_optional_method_effectful_default_skips_absent_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32 = perform Choice.pick()) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add()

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


def test_optional_method_managed_effectful_default_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box:
    pub fn label(self, value: string = perform Choice.pick()) -> string:
        return value

fn choose(value: Option[Box]) -> Option[string] & {Choice}:
    return value?.label()

fn main() -> None:
    let result: Option[string] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[string] = resume `first {1}`
            let second: Option[string] = resume `second {2}`
            print(first ?? 'none')
            return second
    print(result ?? 'none')
""",
        "first 1\nsecond 2\n",
    )


def test_optional_method_effectful_default_after_explicit_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn mark(value: int32) -> int32:
    print(value)
    return value

class Box:
    pub fn add(self, first: int32, second: int32 = perform Choice.pick()) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(mark(1))

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(2)
            return resume 3
    print(result ?? 0)
""",
        "1\n2\n4\n",
    )


def test_optional_method_effectful_argument_and_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, first: int32, second: int32 = perform Choice.pick()) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            return resume 3
    print(result ?? 0)
""",
        "6\n",
    )


def test_optional_method_effectful_default_uses_prior_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, first: int32, second: int32 = perform Choice.pick(first)) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(10)

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            return resume value + 1
    print(result ?? 0)
""",
        "21\n",
    )


def test_optional_method_multiple_effectful_defaults(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, first: int32 = perform Choice.pick(1), second: int32 = perform Choice.pick(first)) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add()

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            return resume value + 1
    print(result ?? 0)
""",
        "1\n2\n5\n",
    )


def test_optional_method_effectful_default_uses_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    value: int32 = 10
    pub fn add(self, value: int32 = perform Choice.pick(self.value)) -> int32:
        return self.value + value

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add()

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            return resume value + 1
    print(result ?? 0)
""",
        "21\n",
    )


def test_optional_method_receiver_default_survives_resumes_and_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: string) -> string:
        ...

class Box:
    value: string
    fn new(value: string):
        self.value = value
    pub fn label(self, value: string = perform Choice.pick(self.value)) -> string:
        return value

fn choose(value: Option[Box]) -> string & {Choice}:
    return value?.label() ?? 'none'

fn main() -> None:
    let result: string = handle choose(Box(`label {1}`)):
        effect Choice.pick(value):
            let first: string = resume value
            let second: string = resume value
            print(first)
            return second
    print(result)
    let aborted: string = handle choose(Box(`label {1}`)):
        effect Choice.pick(value):
            abort `abort {2}`
    print(aborted)
""",
        "label 1\nlabel 1\nabort 2\n",
    )


def test_optional_method_pure_default_precedes_effectful_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn mark() -> int32:
    print(1)
    return 2

class Box:
    pub fn add(self, first: int32 = mark(), second: int32 = perform Choice.pick(first)) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add()

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            return resume value + 1
    print(result ?? 0)
""",
        "1\n2\n5\n",
    )


def test_optional_method_effectful_function_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn fallback(value: int32) -> int32 & {Choice}:
    return perform Choice.pick(value)

class Box:
    pub fn add(self, first: int32, second: int32 = fallback(first)) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(10)

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            return resume value + 1
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick(value):
            return resume value + 1
    print(present ?? 0)
    print(absent ?? 0)
""",
        "21\n0\n",
    )


def test_optional_method_nested_effectful_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, first: int32, second: int32 = perform Choice.pick(first) + 1) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(10)

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick(value):
            return resume value
    print(result ?? 0)
""",
        "21\n",
    )


def test_optional_method_multiple_defaults_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, first: int32 = perform Choice.pick(1), second: int32 = perform Choice.pick(first)) -> int32:
        return first + second

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add() ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick(value):
            if value == 1:
                let first: int32 = resume 2
                let second: int32 = resume 3
                return first + second
            return resume value + 10
    print(result)
""",
        "30\n",
    )


def test_optional_method_effectful_default_in_consecutive_bindings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32 = perform Choice.pick()) -> int32:
        return value + 1

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let first = value?.add()
    let second = value?.add()
    return (first ?? 0) + (second ?? 0)

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "6\n",
    )


def test_optional_method_effectful_default_uses_spread_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn arguments() -> tuple[int32]:
    print(1)
    return (10,)

class Box:
    pub fn add(self, first: int32, second: int32 = perform Choice.pick(first)) -> int32:
        return first + second

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(...arguments()) ?? 0

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            return resume value + 1
    let absent: int32 = handle choose(None):
        effect Choice.pick(value):
            return resume value
    print(present)
    print(absent)
""",
        "1\n10\n21\n0\n",
    )


def test_optional_method_managed_spread_default_across_resumes_and_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: string) -> string:
        ...

fn arguments() -> tuple[string]:
    return (`label {1}`,)

class Box:
    pub fn label(self, first: string, second: string = perform Choice.pick(first)) -> string:
        print(first)
        return second

fn choose(value: Option[Box]) -> string & {Choice}:
    return value?.label(...arguments()) ?? 'none'

fn main() -> None:
    let result: string = handle choose(Box()):
        effect Choice.pick(value):
            let first: string = resume value
            let second: string = resume value
            print(first)
            return second
    print(result)
    let aborted: string = handle choose(Box()):
        effect Choice.pick(value):
            abort `abort {2}`
    print(aborted)
""",
        "label 1\nlabel 1\nlabel 1\nlabel 1\nabort 2\n",
    )


def test_optional_method_default_uses_multiple_spread_arguments(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, first: int32, second: int32, third: int32 = perform Choice.pick(first + second)) -> int32:
        return first + second + third

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(...(2,), ...(3,)) ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick(value):
            return resume value + 1
    print(result)
""",
        "11\n",
    )


def test_optional_effectful_method_with_effectful_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn add(self, value: int32 = perform Choice.pick(1)) -> int32 & {Choice}:
        return value + perform Choice.pick(2)

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add() ?? 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            return resume value + 1
    print(result)
""",
        "1\n2\n5\n",
    )


def test_optional_method_default_runs_after_effect_only_for_present_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn default_value() -> int32:
    print(3)
    return 3

class Box:
    pub fn add(self, first: int32, second: int32 = default_value()) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick())

fn main() -> None:
    let present: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            print(2)
            return resume 2
    let absent: Option[int32] = handle choose(None):
        effect Choice.pick():
            print('unexpected')
            return resume 2
    print(present ?? 0)
    print(absent ?? 0)
""",
        "2\n3\n5\n0\n",
    )


def test_optional_method_default_uses_each_resumed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, first: int32, second: int32 = first) -> int32:
        return first + second

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 2
            let second: Option[int32] = resume 3
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "10\n",
    )
