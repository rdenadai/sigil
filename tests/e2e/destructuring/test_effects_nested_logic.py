"""Nested short-circuit effects for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path
import subprocess
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_match_arm_with_effect_and_rest_inside_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn double(value: int32) -> int32:
    return value * 2

fn choose(items: list[string]) -> int32 & {Choice}:
    return double(match items:
        [head, ...tail] => int32(len(head)) + int32(len(tail)) + perform Choice.pick()
        _ => 0
    )

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "30\n",
        input_data="hello\nworld\n",
    )


def test_effectful_match_statement_arm_preserves_rest(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    match items:
        [head, ...tail] => print(int32(len(head)) + int32(len(tail)) + perform Choice.pick())
        _ => print(0)
    return 3

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "7\n8\n6\n",
        input_data="hello\nworld\n",
    )


def test_effectful_guard_and_statement_arm_preserve_rest(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    match items:
        [head, ...tail] if perform Choice.pick() > 0 => print(int32(len(head)) + int32(len(tail)) + perform Choice.pick())
        _ => print(0)
    return 3

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 1
            return first + second
    print(result)
""",
        "7\n7\n7\n7\n12\n",
        input_data="hello\nworld\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [("resume 1", "7\n"), ("abort 8", "8\n"), ("resume 0", "0\n")],
)
def test_effectful_guard_and_expression_arm_preserve_rest(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    return match items:
        [head, ...tail] if perform Choice.pick() > 0 => int32(len(head)) + int32(len(tail)) + perform Choice.pick()
        _ => 0

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick() => HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\nworld\n",
    )


def test_effectful_match_arm_preserves_tuple_rest(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn size(items: tuple[string, string]) -> int32:
    let (first, second) = items
    return int32(len(first)) + int32(len(second))

fn choose(items: tuple[string, string, string]) -> int32 & {Choice}:
    return match items:
        (head, ...tail) => int32(len(head)) + size(tail) + perform Choice.pick()

fn main() -> None:
    let items: tuple[string, string, string] = (input(), input(), input())
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "33\n",
        input_data="hello\nworld\nthere\n",
    )


@pytest.mark.parametrize(
    ("expression", "fallback"),
    [("int32(len(head)) + perform Choice.pick()", "0"), ("string(perform Choice.pick())", "'empty'")],
)
def test_effectful_match_statement_discards_expression(tmp_path: Path, expression: str, fallback: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    match items:
        [head, ...tail] => EXPRESSION
        _ => FALLBACK
    return 3

fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""".replace("EXPRESSION", expression).replace("FALLBACK", fallback),
        "6\n",
        input_data="hello\n",
    )


def test_effectful_short_circuit_as_call_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn identity(value: bool) -> bool:
    return value

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    return identity(enabled and (value?.add(perform Choice.pick()) ?? 0) > 10)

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


def test_nested_or_preserves_call_argument_order_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn mark(value: int32) -> int32:
    print(value)
    return value

fn combine(left: int32, selected: bool, right: int32) -> bool:
    return selected

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    return combine(mark(1), enabled or (value?.add(perform Choice.pick()) ?? 0) > 10, mark(3))

fn main() -> None:
    let result: bool = handle choose(Box(), false):
        effect Choice.pick():
            print(2)
            let first: bool = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "1\n2\n3\nfalse\n3\ntrue\n",
    )


def test_nested_and_with_effects_on_both_sides(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn identity(value: bool) -> bool:
    return value

fn choose(value: Option[Box]) -> bool & {Choice}:
    return identity((value?.add(perform Choice.pick()) ?? 0) > 10 and (value?.add(perform Choice.pick()) ?? 0) > 10)

fn main() -> None:
    let result: bool = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 2
    print(result)
""",
        "1\n1\ntrue\n",
    )


def test_nested_short_circuit_abort_releases_owned_call_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn label() -> string:
    return `owned:{1}`

fn combine(prefix: string, selected: bool) -> bool:
    print(prefix)
    return selected

fn choose(value: Option[Box]) -> bool & {Choice}:
    return combine(label(), true and (value?.add(perform Choice.pick()) ?? 0) > 10)

fn main() -> None:
    let result: bool = handle choose(Box()):
        effect Choice.pick() => abort false
    print(result)
""",
        "false\n",
    )


def test_nested_short_circuit_in_named_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn combine(first: int32, selected: bool) -> bool:
    return selected

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    return combine(selected=enabled and (value?.add(perform Choice.pick()) ?? 0) > 10, first=1)

fn main() -> None:
    let result: bool = handle choose(Box(), true):
        effect Choice.pick() => resume 2
    print(result)
""",
        "true\n",
    )


def test_nested_short_circuit_in_tuple(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> bool & {Choice}:
    let (selected, number) = (enabled and (value?.add(perform Choice.pick()) ?? 0) > 10, 3)
    print(number)
    return selected

fn main() -> None:
    let result: bool = handle choose(Box(), true):
        effect Choice.pick() => resume 2
    print(result)
""",
        "3\ntrue\n",
    )


def test_nested_short_circuit_effect_on_left_preserves_lazy_right(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn mark() -> bool:
    print(2)
    return true

fn identity(value: bool) -> bool:
    return value

fn choose(value: Option[Box]) -> bool & {Choice}:
    return identity((value?.add(perform Choice.pick()) ?? 0) > 10 and mark())

fn main() -> None:
    let skipped: bool = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 0
    let called: bool = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 2
    print(skipped)
    print(called)
""",
        "1\n1\n2\nfalse\ntrue\n",
    )


def test_nested_short_circuit_retains_owned_prefix_for_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn label() -> string:
    return `owned:{1}`

fn combine(prefix: string, selected: bool) -> bool:
    print(prefix)
    return selected

fn choose(value: Option[Box]) -> bool & {Choice}:
    return combine(label(), true and (value?.add(perform Choice.pick()) ?? 0) > 10)

fn main() -> None:
    let result: bool = handle choose(Box()):
        effect Choice.pick():
            let first: bool = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "owned:1\nfalse\nowned:1\ntrue\n",
    )


def test_effectful_short_circuit_in_match_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:
    return match 1:
        1 if enabled and (value?.add(perform Choice.pick()) ?? 0) > 10 => 7
        _ => 9

fn main() -> None:
    let skipped: int32 = handle choose(Box(), false):
        effect Choice.pick():
            print(1)
            return resume 2
    let called: int32 = handle choose(Box(), true):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""",
        "2\n9\n7\n",
    )


def test_effectful_match_guard_preserves_pattern_and_subject(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn subject() -> int32:
    print(1)
    return 3

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match subject():
        number if number > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => number
        _ => 9

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "1\n9\n3\n",
    )


def test_effectful_short_circuit_in_match_statement_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    match 1:
        number if number > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => print(number)
        _ => print(9)
    return 3

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "1\n3\n",
    )


def test_effectful_match_guard_releases_managed_subject_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match `owned:{1}`:
        label if len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => int32(len(label))
        _ => 9

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => abort 8
    print(result)
""",
        "8\n",
    )


def test_effectful_match_guard_keeps_managed_binding_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match `owned:{1}`:
        label if len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => int32(len(label))
        _ => 9

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "9\n7\n",
    )


def test_effectful_match_guard_restores_shadowed_managed_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let label: string = `outer:{1}`
    return match `subject:{2}`:
        label if len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => int32(len(label))
        _ => int32(len(label))

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "7\n9\n",
    )


def test_effectful_statement_guard_restores_shadowed_managed_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let label: string = `outer:{1}`
    match `subject:{2}`:
        label if len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => print(label)
        _ => print(label)
    return int32(len(label))

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "outer:1\n7\nsubject:2\n7\n",
    )


def test_effectful_match_guard_preserves_loop_continue_and_break(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let count: int32 = 0
    loop count < 4:
        count := count + 1
        match count:
            number if number > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => print(number)
            _ => print(9)
        if count == 1:
            continue
        break
    return count

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "1\n2\n2\n",
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [("abort 8", "cleanup\n8\n"), ("resume 2", "subject:2\ncleanup\ncleanup\n3\n")],
)
def test_effectful_match_guard_runs_finally(tmp_path: Path, action: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    try:
        match `subject:{2}`:
            label if len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => print(label)
            _ => print(9)
    finally:
        print('cleanup')
    return 3

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => ACTION
    print(result)
""".replace("ACTION", action),
        expected,
    )


def test_optimized_effectful_match_guard(tmp_path: Path) -> None:
    program = tmp_path / "optimized.sl"
    program.write_text(
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match `owned:{1}`:
        label if len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10 => int32(len(label))
        _ => 9

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
"""
    )
    result = subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--build-dir", str(tmp_path / "build"), "--optimize", "--run"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n7\n"
    optimized_ir = (tmp_path / "build/optimized_opt.ll").read_text()
    assert "define" in optimized_ir


def test_nested_effectful_call_in_match_guard(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn identity(value: bool) -> bool:
    return value

fn choose(value: Option[Box], enabled: bool) -> int32 & {Choice}:
    return match 1:
        1 if identity(enabled and (value?.add(perform Choice.pick()) ?? 0) > 10) => 7
        _ => 9

fn main() -> None:
    let skipped: int32 = handle choose(Box(), false):
        effect Choice.pick():
            print(1)
            return resume 2
    let called: int32 = handle choose(Box(), true):
        effect Choice.pick():
            print(2)
            return resume 2
    print(skipped)
    print(called)
""",
        "2\n9\n7\n",
    )


def test_nested_effectful_guard_multiple_resumes_with_managed_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn identity(value: bool) -> bool:
    return value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let label: string = `outer:{1}`
    return match `subject:{2}`:
        label if identity(len(label) > 0 and (value?.add(perform Choice.pick()) ?? 0) > 10) => int32(len(label))
        _ => int32(len(label))

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
""",
        "7\n9\n",
    )
