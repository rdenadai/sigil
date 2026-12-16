"""Optional receivers and results across suspension for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_optional_method_list_result_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, value: int32) -> list[int32]:
        return [value]

fn choose(value: Option[Box]) -> Option[list[int32]] & {Choice}:
    return value?.label(perform Choice.pick())

fn main() -> None:
    let result: Option[list[int32]] = handle choose(Box()):
        effect Choice.pick():
            return resume 7
    print(result ?? [])
""",
        "[7]\n",
    )


def test_option_binding_skips_effect_for_present_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let result = value ?? perform Choice.pick()
    return result + 10

fn main() -> None:
    let result: int32 = handle choose(5):
        effect Choice.pick():
            print('unexpected')
            return resume 2
    print(result)
""",
        "15\n",
    )


def test_option_binding_preserves_managed_locals_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let label = `value {1}`
    let result = value ?? perform Choice.pick()
    print(label)
    return result

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "value 1\nvalue 1\n5\n",
    )


def test_effectful_optional_receiver_and_argument_short_circuit(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn box() -> Option[Box]:
        ...
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose() -> Option[int32] & {Choice}:
    return (perform Choice.box())?.add(perform Choice.pick())

fn main() -> None:
    let present: Option[int32] = handle choose():
        effect Choice.box() => resume Box()
        effect Choice.pick() => resume 3
    print(present ?? 0)
    let absent: Option[int32] = handle choose():
        effect Choice.box() => resume None
        effect Choice.pick():
            print('unexpected')
            return resume 3
    print(absent ?? 0)
""",
        "13\n0\n",
    )


def test_effectful_optional_receiver_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn box() -> Option[Box]:
        ...
    fn pick() -> int32:
        ...

class Box:
    label: string
    fn new(label: string):
        self.label = label
    pub fn show(self, value: int32) -> int32:
        print(self.label)
        return value

fn choose() -> Option[int32] & {Choice}:
    return (perform Choice.box())?.show(perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose():
        effect Choice.box() => resume Box(`box {1}`)
        effect Choice.pick():
            let first: Option[int32] = resume 2
            let second: Option[int32] = resume 3
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "box 1\nbox 1\n5\n",
    )


def test_effectful_optional_receiver_released_on_argument_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn box() -> Option[Box]:
        ...
    fn pick() -> int32:
        ...

class Box:
    label: string
    fn new(label: string):
        self.label = label
    pub fn show(self, value: int32) -> int32:
        print(self.label)
        return value

fn choose() -> Option[int32] & {Choice}:
    return (perform Choice.box())?.show(perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose():
        effect Choice.box() => resume Box(`box {1}`)
        effect Choice.pick():
            abort 7
    print(result ?? 0)
""",
        "7\n",
    )


def test_effectful_optional_receiver_field_access(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn box() -> Option[Box]:
        ...

class Box:
    value: int32 = 3

fn choose() -> Option[int32] & {Choice}:
    return (perform Choice.box())?.value

fn main() -> None:
    let present: Option[int32] = handle choose():
        effect Choice.box() => resume Box()
    let absent: Option[int32] = handle choose():
        effect Choice.box() => resume None
    print(present ?? 0)
    print(absent ?? 0)
""",
        "3\n0\n",
    )


def test_optional_method_argument_runs_only_for_some_with_effects(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick())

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


def test_optional_method_body_performs_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32 & {Choice}:
        return value + perform Choice.pick()

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.add(10) ?? 0

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 4
    print(present)
    print(absent)
""",
        "13\n0\n",
    )


def test_optional_effectful_method_managed_result_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: string) -> string:
        ...

class Box:
    value: string
    fn new(value: string):
        self.value = value
    pub fn label(self) -> string & {Choice}:
        return perform Choice.pick(self.value)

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
    let absent: string = handle choose(None):
        effect Choice.pick(value) => resume value
    print(absent)
    let aborted: string = handle choose(Box(`label {1}`)):
        effect Choice.pick(value):
            abort `abort {2}`
    print(aborted)
""",
        "label 1\nlabel 1\nnone\nabort 2\n",
    )


def test_chained_optional_access_after_effectful_method_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class ResultBox:
    value: int32
    fn new(value: int32):
        self.value = value

class Box:
    pub fn make(self, value: int32) -> ResultBox:
        return ResultBox(value)

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.make(perform Choice.pick())?.value ?? 0

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume 3
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 4
    print(present)
    print(absent)
""",
        "3\n0\n",
    )


def test_optional_effectful_method_with_optional_result_and_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Box:
    pub fn find(self) -> Option[int32] & {Choice}:
        let value = perform Choice.pick(1)
        if value == 0:
            return None
        return value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return value?.find() ?? perform Choice.pick(2)

fn main() -> None:
    let empty: int32 = handle choose(Box()):
        effect Choice.pick(value):
            print(value)
            if value == 1:
                return resume 0
            return resume 8
    let absent: int32 = handle choose(None):
        effect Choice.pick(value):
            print(value)
            return resume 9
    print(empty)
    print(absent)
""",
        "1\n2\n2\n8\n9\n",
    )


def test_optional_method_managed_result_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, value: int32) -> string:
        return `value {value}`

fn choose(value: Option[Box]) -> Option[string] & {Choice}:
    return value?.label(perform Choice.pick())

fn main() -> None:
    let result: Option[string] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[string] = resume 1
            let second: Option[string] = resume 2
            print(first ?? 'missing')
            return second
    print(result ?? 'missing')
""",
        "value 1\nvalue 2\n",
    )


def test_optional_method_managed_result_on_none_and_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, value: int32) -> string:
        return `value {value}`

fn choose(value: Option[Box]) -> Option[string] & {Choice}:
    return value?.label(perform Choice.pick())

fn main() -> None:
    let absent: Option[string] = handle choose(None):
        effect Choice.pick():
            print('unexpected')
            return resume 1
    let aborted: Option[string] = handle choose(Box()):
        effect Choice.pick():
            abort None
    print(absent ?? 'absent')
    print(aborted ?? 'aborted')
""",
        "absent\naborted\n",
    )


def test_optional_method_receiver_survives_multiple_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            let first: Option[int32] = resume 1
            let second: Option[int32] = resume 2
            return (first ?? 0) + (second ?? 0)
    print(result ?? 0)
""",
        "23\n",
    )


def test_optional_method_receiver_is_released_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> Option[int32] & {Choice}:
    return value?.add(perform Choice.pick())

fn main() -> None:
    let result: Option[int32] = handle choose(Box()):
        effect Choice.pick():
            abort None
    print(result ?? 0)
""",
        "0\n",
    )
