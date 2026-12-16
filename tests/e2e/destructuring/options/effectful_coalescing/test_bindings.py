"""Effectful fallback bindings for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_option_fallback_runs_only_for_none_with_effects(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    return value ?? perform Choice.pick()

fn main() -> None:
    let present: int32 = handle choose(5):
        effect Choice.pick():
            print('performed')
            return resume 1
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            print('performed')
            return resume 2
    print(present)
    print(absent)
""",
        "performed\n5\n2\n",
    )


def test_managed_option_fallback_return_short_circuits(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose(value: Option[string]) -> string & {Choice}:
    return value ?? perform Choice.pick()

fn main() -> None:
    let present: string = handle choose(`present {1}`):
        effect Choice.pick():
            print('unexpected')
            return resume 'wrong'
    let absent: string = handle choose(None):
        effect Choice.pick():
            return resume `fallback {2}`
    print(present)
    print(absent)
""",
        "present 1\nfallback 2\n",
    )


def test_managed_option_fallback_return_accepts_computed_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn maybe_present() -> Option[string]:
    return `present {1}`

fn maybe_none() -> Option[string]:
    return None

fn choose_present() -> string & {Choice}:
    return maybe_present() ?? perform Choice.pick()

fn choose_none() -> string & {Choice}:
    return maybe_none() ?? perform Choice.pick()

fn main() -> None:
    let present: string = handle choose_present():
        effect Choice.pick():
            print('unexpected')
            return resume 'wrong'
    let absent: string = handle choose_none():
        effect Choice.pick():
            return resume `fallback {2}`
    print(present)
    print(absent)
""",
        "present 1\nfallback 2\n",
    )


def test_option_fallback_runs_after_effectful_expression(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn maybe() -> Option[int32]:
    return None

fn choose() -> int32 & {Choice}:
    let value = maybe() ?? 1 + perform Choice.pick()
    return value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            return resume 10
    print(result)
""",
        "11\n",
    )


def test_optional_method_result_feeds_effectful_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Holder:
    pub value: int32 = 5
    pub fn get(self) -> int32:
        return self.value

fn choose(holder: Option[Holder]) -> int32 & {Choice}:
    let value = holder?.get() ?? perform Choice.pick()
    return value

fn main() -> None:
    let present: int32 = handle choose(Holder()):
        effect Choice.pick():
            print('unexpected')
            return resume 99
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            return resume 42
    print(present)
    print(absent)
""",
        "5\n42\n",
    )


def test_option_fallback_in_binding_resumes_before_following_code(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let result = value ?? perform Choice.pick()
    return result + 10

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_consecutive_option_fallback_bindings_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let first = value ?? perform Choice.pick()
    let second = value ?? perform Choice.pick()
    return first + second

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick() => resume 2
    print(result)
""",
        "4\n",
    )


def test_consecutive_option_fallbacks_short_circuit_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(left: Option[int32], right: Option[int32]) -> int32 & {Choice}:
    let first = left ?? perform Choice.pick()
    let second = right ?? perform Choice.pick()
    return first + second

fn main() -> None:
    let first: int32 = handle choose(5, None):
        effect Choice.pick():
            let a: int32 = resume 2
            let b: int32 = resume 3
            return a + b
    print(first)
    let second: int32 = handle choose(None, 5):
        effect Choice.pick():
            let a: int32 = resume 2
            let b: int32 = resume 3
            return a + b
    print(second)
""",
        "15\n15\n",
    )


def test_option_fallback_binding_runs_cleanup_on_resume_and_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose(value: Option[string]) -> string & {Choice}:
    try:
        let label = value ?? perform Choice.pick()
        return label
    finally:
        print('cleanup')

fn main() -> None:
    let first: string = handle choose(None):
        effect Choice.pick() => resume `value {1}`
    print(first)
    let second: string = handle choose(None):
        effect Choice.pick():
            abort `abort {2}`
    print(second)
""",
        "cleanup\ncleanup\nvalue 1\ncleanup\nabort 2\n",
    )


def test_managed_option_fallback_in_binding_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose(value: Option[string]) -> string & {Choice}:
    let result = value ?? perform Choice.pick()
    return result

fn main() -> None:
    let result: string = handle choose(None):
        effect Choice.pick():
            let first: string = resume `first {1}`
            let second: string = resume `second {2}`
            print(first)
            return second
    print(result)
""",
        "first 1\nsecond 2\n",
    )


def test_managed_option_binding_preserves_present_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose(value: Option[string]) -> string & {Choice}:
    let result = value ?? perform Choice.pick()
    return result

fn main() -> None:
    let value = `present {1}`
    let result: string = handle choose(value):
        effect Choice.pick():
            print('unexpected')
            return resume 'fallback'
    print(result)
    print(value)
""",
        "present 1\npresent 1\n",
    )


def test_managed_option_binding_accepts_computed_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn maybe_present() -> Option[string]:
    return `present {1}`

fn maybe_none() -> Option[string]:
    return None

fn choose_present() -> string & {Choice}:
    let value = maybe_present() ?? perform Choice.pick()
    return value

fn choose_none() -> string & {Choice}:
    let value = maybe_none() ?? perform Choice.pick()
    return value

fn main() -> None:
    let present: string = handle choose_present():
        effect Choice.pick():
            print('unexpected')
            return resume 'wrong'
    let absent: string = handle choose_none():
        effect Choice.pick():
            return resume `fallback {2}`
    print(present)
    print(absent)
""",
        "present 1\nfallback 2\n",
    )


def test_list_option_fallback_accepts_computed_operand(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn maybe_list() -> Option[list[int32]]:
    return [1, 2]

fn maybe_none() -> Option[list[int32]]:
    return None

fn choose_present() -> list[int32] & {Choice}:
    let value = maybe_list() ?? perform Choice.pick()
    return value

fn choose_none() -> list[int32] & {Choice}:
    let value = maybe_none() ?? perform Choice.pick()
    return value

fn main() -> None:
    let present: list[int32] = handle choose_present():
        effect Choice.pick():
            print('unexpected')
            return resume [9]
    let absent: list[int32] = handle choose_none():
        effect Choice.pick():
            return resume [3, 4]
    print(present.len())
    print(absent.len())
""",
        "2\n2\n",
    )


def test_record_option_fallback_binding_preserves_ownership(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Config:
        ...

record Config:
    host: string
    port: int32

fn choose(value: Option[Config]) -> int32 & {Choice}:
    let config = value ?? perform Choice.pick()
    print(config.host)
    return config.port

fn main() -> None:
    let present: int32 = handle choose(Config { host: `present {1}`, port: 4 }):
        effect Choice.pick():
            print('unexpected')
            return resume Config { host: 'wrong', port: 0 }
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume Config { host: `first {1}`, port: 2 }
            let second: int32 = resume Config { host: `second {2}`, port: 3 }
            return first + second
    print(absent)
""",
        "present 1\n4\nfirst 1\nsecond 2\n5\n",
    )


def test_record_option_fallback_abort_releases_captured_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Config:
        ...

record Config:
    host: string
    port: int32

fn choose(value: Option[Config]) -> int32 & {Choice}:
    let prefix = `prefix {1}`
    let config = value ?? perform Choice.pick()
    print(prefix)
    return config.port

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            abort 7
    print(result)
""",
        "7\n",
    )


def test_tuple_option_fallback_preserves_managed_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[string, int32]:
        ...

fn choose(value: Option[tuple[string, int32]]) -> int32 & {Choice}:
    let pair = value ?? perform Choice.pick()
    let (label, number) = pair
    print(label)
    return number

fn main() -> None:
    let present: int32 = handle choose((`present {1}`, 4)):
        effect Choice.pick() => resume ('wrong', 0)
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume (`first {1}`, 2)
            let second: int32 = resume (`second {2}`, 3)
            return first + second
    print(absent)
""",
        "present 1\n4\nfirst 1\nsecond 2\n5\n",
    )


def test_destructuring_coalesce_effectful_fallback_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[string, int32]:
        ...

fn choose(value: Option[tuple[string, int32]]) -> int32 & {Choice}:
    let (label, number) = value ?? perform Choice.pick()
    print(label)
    return number

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume (`first {1}`, 2)
            let second: int32 = resume (`second {2}`, 3)
            return first + second
    print(result)
""",
        "first 1\nsecond 2\n5\n",
    )


def test_destructuring_coalesce_assignment_does_not_publish_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[string, int32]:
        ...

fn choose(value: Option[tuple[string, int32]]) -> int32 & {Choice}:
    let label = `original {1}`
    let number = 2
    try:
        (label, number) := value ?? perform Choice.pick()
        return number
    finally:
        print(label)
        print(number)

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            abort 7
    print(result)
""",
        "original 1\n2\n7\n",
    )


def test_destructuring_coalesce_present_value_skips_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[string, int32]:
        ...

fn choose(value: Option[tuple[string, int32]]) -> int32 & {Choice}:
    let (label, number) = value ?? perform Choice.pick()
    print(label)
    return number

fn main() -> None:
    let result: int32 = handle choose((`present {1}`, 2)):
        effect Choice.pick():
            print('unexpected')
            return resume ('wrong', 0)
    print(result)
""",
        "present 1\n2\n",
    )
