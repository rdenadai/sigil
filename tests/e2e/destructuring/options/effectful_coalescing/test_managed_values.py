"""Managed payloads across effectful fallbacks for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_map_option_fallback_preserves_values_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> map[string, int32]:
        ...

fn choose(value: Option[map[string, int32]]) -> int32 & {Choice}:
    let items = value ?? perform Choice.pick()
    return int32(len(items))

fn main() -> None:
    let present: int32 = handle choose({'a': 1}):
        effect Choice.pick() => resume {'wrong': 0}
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume {'a': 1, 'b': 2}
            let second: int32 = resume {'c': 3}
            return first + second
    print(absent)
""",
        "1\n3\n",
    )


def test_set_option_fallback_preserves_values_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> set[int32]:
        ...

fn choose(value: Option[set[int32]]) -> int32 & {Choice}:
    let items = value ?? perform Choice.pick()
    return int32(len(items))

fn main() -> None:
    let present: int32 = handle choose({1}):
        effect Choice.pick() => resume {0}
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume {1, 2}
            let second: int32 = resume {3}
            return first + second
    print(absent)
""",
        "1\n3\n",
    )


def test_class_option_fallback_preserves_values_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box:
        ...

class Box:
    value: int32 = 3

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let box = value ?? perform Choice.pick()
    return box.value

fn main() -> None:
    let present: int32 = handle choose(Box()):
        effect Choice.pick() => resume Box()
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume Box()
            let second: int32 = resume Box()
            return first + second
    print(absent)
""",
        "3\n6\n",
    )


def test_array_option_fallback_preserves_values_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> array[int32, 2]:
        ...

fn choose(value: Option[array[int32, 2]]) -> int32 & {Choice}:
    let items = value ?? perform Choice.pick()
    return items.get(0) + items.get(1)

fn main() -> None:
    let present: int32 = handle choose(![1, 2]):
        effect Choice.pick() => resume ![0, 0]
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume ![1, 2]
            let second: int32 = resume ![3, 4]
            return first + second
    print(absent)
""",
        "3\n10\n",
    )


def test_array_option_fallback_preserves_managed_elements(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> array[string, 1]:
        ...

fn choose(value: Option[array[string, 1]]) -> int32 & {Choice}:
    let items = value ?? perform Choice.pick()
    let label = items.get(0)
    print(label)
    return 1

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume ![`first {1}`]
            let second: int32 = resume ![`second {2}`]
            return first + second
    print(result)
""",
        "first 1\nsecond 2\n2\n",
    )


def test_generic_record_option_fallback_preserves_managed_fields(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box[string]:
        ...

record Box[T]:
    label: T

fn choose(value: Option[Box[string]]) -> int32 & {Choice}:
    let box = value ?? perform Choice.pick()
    print(box.label)
    return 1

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume Box[string] { label: `first {1}` }
            let second: int32 = resume Box[string] { label: `second {2}` }
            return first + second
    print(result)
""",
        "first 1\nsecond 2\n2\n",
    )


def test_generic_class_option_fallback_preserves_managed_fields(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Box[string]:
        ...

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

fn choose(value: Option[Box[string]]) -> int32 & {Choice}:
    let box = value ?? perform Choice.pick()
    print(box.value)
    return 1

fn main() -> None:
    let present: int32 = handle choose(Box[string](`present {0}`)):
        effect Choice.pick() => resume Box[string]('wrong')
    print(present)
    let result: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume Box[string](`first {1}`)
            let second: int32 = resume Box[string](`second {2}`)
            return first + second
    print(result)
""",
        "present 0\n1\nfirst 1\nsecond 2\n2\n",
    )


@pytest.mark.parametrize(
    "kind",
    [
        "tuple[string, int32]",
        "list[string]",
        "map[string, int32]",
        "set[string]",
        "array[string, 1]",
        "Option[string]",
        "Box[string]",
    ],
)
def test_compound_option_fallback_releases_captured_values_on_abort(tmp_path: Path, kind: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> {kind}:
        ...

record Box[T]:
    value: T

fn choose(value: Option[{kind}]) -> int32 & {{Choice}}:
    let prefix = `prefix {{1}}`
    let item = value ?? perform Choice.pick()
    print(prefix)
    return 1

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            abort 7
    print(result)
""",
        "7\n",
    )


def test_nested_option_fallback_preserves_managed_payloads(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose(value: Option[Option[string]]) -> string & {Choice}:
    let item = value ?? perform Choice.pick()
    return item ?? 'empty'

fn main() -> None:
    let result: string = handle choose(None):
        effect Choice.pick():
            let first: string = resume `first {1}`
            let second: string = resume None
            print(first)
            return second
    print(result)
""",
        "first 1\nempty\n",
    )
