"""Catch clauses do not intercept successful handler continuations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_clause_catch_does_not_run_when_resume_completes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            try:
                return resume 1
            catch _:
                return 99
    print(result)
""",
        "11\n",
    )


@pytest.mark.parametrize(("source", "expected"), [("Err('failed')", "7\n"), ("Ok(2)", "2\n")])
@pytest.mark.parametrize("pattern", ["_", ""])
def test_clause_catch_recovers_result_error_before_resuming(
    tmp_path: Path, source: str, expected: str, pattern: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try SOURCE
                return resume value
            catch PATTERN:
                return Ok(7)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("SOURCE", source).replace("PATTERN", pattern),
        expected,
    )


def test_clause_catch_runs_effectful_prefix_before_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.read()

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let before: int32 = read()
                let value: int32 = try Err('failed')
                return resume value
            catch _:
                print(label)
                return Ok(7)

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.read():
            print('read')
            return resume 2
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "read\nowned\n7\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("return resume 2", "read\nowned\ncleanup\ncleanup\n7\n"),
        (
            "let first: Result[int32, string] = resume 2\n            let second: Result[int32, string] = resume 3\n            return first",
            "read\nowned\ncleanup\nowned\ncleanup\ncleanup\n7\n",
        ),
    ],
)
def test_clause_finally_covers_effectful_prefix_and_catch(tmp_path: Path, outer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.read()

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let before: int32 = read()
                let value: int32 = try Err('failed')
                return resume value
            catch _:
                print(label)
                return Ok(7)
            finally:
                print('cleanup')

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.read():
            print('read')
            OUTER_CLAUSE
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_effectful_catch_prefix_preserves_managed_value(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: effectful catch prefixes transfer managed values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.read()

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let before: string = read()
                print(before)
                let value: int32 = try Err('failed')
                return resume value
            catch _:
                return Ok(7)
            finally:
                print('cleanup')

fn main() -> None:
    let result: Result[int32, string] = handle route(choose):
        effect Choice.pick() => resume 0
        effect Choice.read():
            let first: Result[int32, string] = resume input()
            let second: Result[int32, string] = resume input()
            return first
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "one\ncleanup\ntwo\ncleanup\ncleanup\n7\n",
        input_data="one\ntwo\n",
    )


@pytest.mark.parametrize("suffix", ["read()", "perform Choice.read()"])
def test_clause_catch_success_runs_effectful_suffix_before_finally(tmp_path: Path, suffix: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.read()

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try Ok(2)
                let extra: int32 = SUFFIX
                return resume value + extra
            catch _:
                return Ok(7)
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.read() => resume 3
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("SUFFIX", suffix),
        "owned\nowned\n5\n",
    )


def test_clause_catch_success_selects_effectful_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try Ok(2)
                if value > 1:
                    let extra: int32 = perform Choice.read()
                    return resume extra
                else:
                    return resume value
            catch _:
                return Ok(7)

fn main() -> None:
    let result: Result[int32, string] = handle route(choose):
        effect Choice.pick() => resume 0
        effect Choice.read() => resume 3
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "3\n",
    )


def test_clause_catch_selects_error_pattern_without_losing_payload(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('second')
                return resume value
            catch Err('first') or Err('second'):
                return Ok(7)
            catch _:
                return Ok(0)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "7\n",
    )


def test_clause_catch_binding_releases_managed_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                print(failure)
                return Ok(7)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "failed\n7\n",
    )


def test_clause_catch_binding_can_return_borrowed_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                return Err(failure)
    match result:
        Err(error) => print(error)
        _ => print('unexpected')
""",
        "failed\n",
    )


def test_clause_catch_can_resume_after_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                print(failure)
                return resume 3
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "failed\n3\n",
    )


def test_clause_catch_runs_finally_after_handling_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                print(failure)
                return Ok(7)
            finally:
                print('cleanup')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "failed\ncleanup\n7\n",
    )


def test_clause_catch_binding_survives_resumed_outer_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn next() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    let next_value: int32 = perform Choice.next()
    return Ok(picked + next_value)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                let branch: Result[int32, string] = resume 3
                return Err(failure)
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.next() => resume 2
    match result:
        Err(error) => print(error)
        _ => print('unexpected')
""",
        "owned\nowned\nfailed\n",
    )


def test_clause_catch_borrows_result_from_outer_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let source: Result[int32, string] = Err('failed')
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try source
                return resume value
            catch _:
                return Ok(7)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "7\n",
    )


@pytest.mark.parametrize(("source", "expected"), [("Err('failed')", "7\n"), ("Ok(2)", "2\n")])
def test_clause_catch_recovers_outer_performed_result_error(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try perform Choice.read()
                return resume value
            catch _:
                return Ok(7)

fn main() -> None:
    let result: Result[int32, string] = handle route(choose):
        effect Choice.pick() => resume 0
        effect Choice.read() => resume SOURCE
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("SOURCE", source),
        expected,
    )


def test_clause_catch_recovers_effectful_result_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> Result[int32, string]:
        ...

fn read() -> Result[int32, string] & {Choice}:
    return perform Choice.read()

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try read()
                return resume value
            catch _:
                return Ok(7)

fn main() -> None:
    let result: Result[int32, string] = handle route(choose):
        effect Choice.pick() => resume 0
        effect Choice.read() => resume Err('failed')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "7\n",
    )


def test_clause_catch_recovers_pure_result_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read() -> Result[int32, string]:
    return Err('failed')

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try read()
                return resume value
            catch _:
                return Ok(7)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "7\n",
    )


def test_clause_catch_success_transfers_managed_value_to_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> Result[string, string] & {Choice}:
    let picked: string = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.pick():
            try:
                let value: string = try Ok('owned')
                return resume value
            catch _:
                return Ok('fallback')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "owned\n",
    )


def test_clause_catch_success_releases_unused_managed_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> Result[string, string] & {Choice}:
    let picked: string = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.pick():
            try:
                let value: string = try Ok('owned')
                return Ok('other')
            catch _:
                return Ok('fallback')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "other\n",
    )


def test_clause_catch_success_borrows_outer_managed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> Result[string, string] & {Choice}:
    let picked: string = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let source: Result[string, string] = Ok('owned')
    let result: Result[string, string] = handle choose():
        effect Choice.pick():
            try:
                let value: string = try source
                return Ok('other')
            catch _:
                return Ok('fallback')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "other\n",
    )


def test_clause_catch_uses_local_before_resuming(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _:
                let recovered: int32 = 2
                return resume recovered
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "2\n",
    )


def test_clause_catch_performs_recovery_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn retry() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _:
                let recovered: int32 = perform Choice.retry()
                return resume recovered

fn main() -> None:
    let result: Result[int32, string] = handle route(choose):
        effect Choice.pick() => resume 0
        effect Choice.retry() => resume 3
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "3\n",
    )


def test_clause_catch_error_binding_survives_outer_recovery(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn retry() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                let recovered: int32 = perform Choice.retry()
                print(failure)
                return Err(failure)

fn main() -> None:
    let result: Result[int32, string] = handle route(choose):
        effect Choice.pick() => resume 0
        effect Choice.retry() => resume 3
    match result:
        Err(error) => print(error)
        _ => print('unexpected')
""",
        "failed\nfailed\n",
    )


def test_clause_catch_binding_and_finally_survive_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn next() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    let next_value: int32 = perform Choice.next()
    return Ok(picked + next_value)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                let value: int32 = try Err('failed')
                return resume value
            catch _ as failure:
                let branch: Result[int32, string] = resume 3
                return Err(failure)
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.next() => resume 2
    match result:
        Err(error) => print(error)
        _ => print('unexpected')
""",
        "owned\nowned\nfailed\n",
    )


def test_clause_catch_propagates_unmatched_result_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err('second')
                return resume value
            catch Err('first'):
                return Ok(7)
    match result:
        Err(error) => print(error)
        _ => print('unexpected')
""",
        "second\n",
    )


def test_clause_catch_propagates_borrowed_unmatched_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let source: Result[int32, string] = Err('second')
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try source
                return resume value
            catch Err('first'):
                return Ok(7)
    match result:
        Err(error) => print(error)
        _ => print('unexpected')
""",
        "second\n",
    )


def test_clause_catch_binding_releases_managed_class_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Failure:
    message: string = 'bad'

effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, Failure] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn main() -> None:
    let result: Result[int32, Failure] = handle choose():
        effect Choice.pick():
            try:
                let value: int32 = try Err(Failure())
                return resume value
            catch _ as failure:
                print(failure.message)
                return Ok(7)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "bad\n7\n",
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [("Err('failed')", "prefix\nowned\n7\n"), ("Ok(2)", "prefix\nsuffix\n2\n")],
)
def test_clause_catch_preserves_prefix_and_skips_suffix_on_error(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            try:
                print('prefix')
                let value: int32 = try perform Choice.read()
                print('suffix')
                return resume value
            catch _:
                print(label)
                return Ok(7)

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.read() => resume SOURCE
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("SOURCE", source),
        expected,
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # The clause resumed by the outer handler runs its cleanup, and then the one it was cloned from.
        ("Err('failed')", "catch:prefix:owned\n" + "finally:prefix:owned\n" * 2 + "7\n"),
        ("Ok(2)", "finally:prefix:owned\n" * 2 + "2\n"),
    ],
)
def test_clause_catch_retains_managed_prefix_across_outer_result(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Ok(picked)

fn route(callback: Callable[Result[int32, string]] & {Choice}, label: string) -> Result[int32, string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            let prefix: string = `prefix:{label}`
            try:
                let value: int32 = try perform Choice.read()
                return resume value
            catch _:
                print(`catch:{prefix}`)
                return Ok(7)
            finally:
                print(`finally:{prefix}`)

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle route(choose, label):
        effect Choice.pick() => resume 0
        effect Choice.read() => resume SOURCE
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("SOURCE", source),
        expected,
    )
