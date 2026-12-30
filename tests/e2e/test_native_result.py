from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def _llvm_function(ir_text: str, name: str) -> str:
    if os.environ.get("SIGIL_STANDALONE_E2E"):
        name = "sigil_" + ("$entry:" + name.removeprefix("sigil__")).encode().hex()
    match = re.search(
        rf'^define\b[^\n]*@"?{re.escape(name)}"?\([^\n]*\) \{{.*?^\}}',
        ir_text,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"LLVM function '{name}' not found"
    return match.group()


def test_native_result_try_success_path(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Ok(7)

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse()
            print(value + 1)
            return Ok(value + 1)

        fn main() -> None:
            let _ = compute()
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "8\n"


def test_native_result_try_error_path_returns_without_following_code(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse()
            print(99)
            return Ok(value + 1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_iterator_for_error_runs_catch_and_finally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    try:
        for value in iter(values):
            values.append(3)
    catch Err(error):
        print('caught')
    finally:
        print('finally')
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "caught\nfinally\n"


def test_iterator_error_can_be_returned_from_catch_after_cursor_cleanup(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    try:
        for value in iter(values):
            values.append(3)
    catch Err(error):
        return Err(error)
    return Ok(None)
""",
    )

    assert result.returncode != 0
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_iterator_error_remains_sticky_across_catches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    let cursor: Iterator[int32] = iter(values)
    let first: Result[Option[int32], PipelineError] = next(cursor)
    values.append(3)
    try:
        let first_value: Option[int32] = try next(cursor)
    catch Err(error):
        print('first error')
    try:
        let second_value: Option[int32] = try next(cursor)
    catch Err(error):
        print('same error')
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "first error\nsame error\n"


def test_native_result_catch_runs_finally_before_continuing(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Err(error):
                print('caught')
            finally:
                print('finally')
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "caught\nfinally\ntrue\n"


def test_native_loop_exits_run_each_finally_once(tmp_path: Path) -> None:
    # Coverage program: docs/examples/03-advanced/17-result-and-try.sl.
    run_with_asan(
        tmp_path,
        """
        fn fail(n: int32) -> Result[int32, string]:
            if n > 0:
                return Err('bad')
            return Ok(n)

        fn run() -> Result[None, string]:
            for i in range(3):
                try:
                    try:
                        let v = try fail(i)
                        if v == 0:
                            continue
                    catch Err(e):
                        break
                finally:
                    print(`outer {i}`)
            let names: list[string] = [`a{1}`, `b{2}`]
            for n in names:
                try:
                    let s = `x{n}`
                    loop true:
                        print(`y{s}`)
                        break
                finally:
                    print(`finally {n}`)
            return Ok(None)

        fn main() -> None:
            print(run() == Ok(None))
        """,
        "outer 0\nouter 1\nyxa1\nfinally a1\nyxb2\nfinally b2\ntrue\n",
    )


@pytest.mark.parametrize(
    "source, expected",
    [
        pytest.param(
            """
        fn fail(n: int32) -> Result[int32, string]:
            if n > 0:
                return Err(`bad{n}`)
            return Ok(n)

        fn direct() -> Result[int32, string]:
            for k in range(3):
                try:
                    try:
                        let v = try fail(k)
                        print(`ok {v}`)
                    finally:
                        print(`F {k}`)
                        if k == 1:
                            break
                finally:
                    print(`G {k}`)
            return Ok(7)

        fn main() -> None:
            match direct():
                Ok(v) => print(v)
                Err(e) => print(e)
                _ => print('x')
            """,
            "ok 0\nF 0\nG 0\nF 1\nG 1\n7\n",
            id="error_with_break_in_finally",
        ),
        pytest.param(
            """
        fn fail(n: int32) -> Result[int32, string]:
            if n > 0:
                return Err(`bad{n}`)
            return Ok(n)

        fn walked() -> Result[int32, string]:
            for k in range(3):
                try:
                    try:
                        let v = try fail(k)
                        print(`ok {v}`)
                    finally:
                        print(`F {k}`)
                        try:
                            let w = try fail(k)
                            print(`w {w}`)
                        catch Err(e):
                            break
                finally:
                    print(`G {k}`)
            return Ok(7)

        fn main() -> None:
            match walked():
                Ok(v) => print(v)
                Err(e) => print(e)
                _ => print('x')
            """,
            "ok 0\nF 0\nw 0\nG 0\nF 1\nG 1\n7\n",
            id="error_with_break_from_catch_in_finally",
        ),
        pytest.param(
            """
        fn fail(n: int32) -> Result[int32, string]:
            if n > 0:
                return Err(`bad{n}`)
            return Ok(n)

        fn walked() -> Result[list[string], string]:
            for k in range(3):
                try:
                    try:
                        return Ok([`ret{k}`])
                    finally:
                        print(`F {k}`)
                        try:
                            let w = try fail(1)
                            print(`w {w}`)
                        catch Err(e):
                            break
                finally:
                    print(`G {k}`)
            return Ok([`end{1}`])

        fn main() -> None:
            match walked():
                Ok(v) => print(v)
                Err(e) => print(e)
                _ => print('x')
            """,
            "F 0\nG 0\n[end1]\n",
            id="return_with_break_from_catch_in_finally",
        ),
    ],
)
def test_native_loop_exit_through_outer_finally_releases_pending_values(
    tmp_path: Path, source: str, expected: str
) -> None:
    # A break in an inner finally leaves through the outer finally, which frees the replaced pending value.
    # Coverage program: docs/examples/03-advanced/17-result-and-try.sl.
    run_with_asan(tmp_path, source, expected)


def test_native_main_discarded_try_keeps_managed_success_and_propagates_error(tmp_path: Path) -> None:
    # A `try` statement in main, on Result[None, E] and on managed success types.
    # Coverage program: docs/examples/03-advanced/17-result-and-try.sl.
    run_with_asan(
        tmp_path,
        """
        fn check() -> Result[None, PipelineError]:
            return Ok(None)

        fn names() -> Result[list[string], PipelineError]:
            return Ok([`a{1}`])

        fn text() -> Result[string, PipelineError]:
            return Ok(`s{1}`)

        fn main() -> Result[None, PipelineError]:
            try check()
            try names()
            try text()
            print('after')
            return Ok(None)
        """,
        "after\n",
    )

    error_path = tmp_path / "error"
    error_path.mkdir()
    result = run_program(
        error_path,
        """
        fn check() -> Result[None, PipelineError]:
            return Ok(None)

        fn main() -> Result[None, PipelineError]:
            try check()
            let values: array[int32, 2] = ![1, 2]
            let cursor: Iterator[int32] = iter(values)
            let first: Result[Option[int32], PipelineError] = next(cursor)
            values.set(0, 9)
            try next(cursor)
            print('not reached')
            return Ok(None)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 1, result.stderr
    assert result.stdout == ""
    assert "pipeline error [source_mutated]: source mutated during iteration" in result.stderr


def test_native_result_unhandled_error_runs_finally_before_propagating(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Ok(value):
                print('unreachable')
            finally:
                print('finally')
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('bad'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_return_runs_finally_before_returning(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                return Ok(1)
            finally:
                print('finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_catch_return_runs_finally_before_returning(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Err(error):
                return Ok(0)
            finally:
                print('finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_catch_return_has_finally_cfg_when_body_falls_through(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = 1
            catch Err(error):
                return Ok(0)
            finally:
                print('finally')
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_nested_unhandled_error_reaches_outer_catch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                try:
                    let value: int32 = try Err('bad')
                    let unrelated: Result[int32, int32] = Ok(1)
                    return Ok(value)
                catch Ok(value):
                    print('unreachable')
                return Err('fallback')
            catch Err(error):
                return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_handler_ignores_unrelated_result_error_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                let unrelated: Result[int32, int32] = Ok(1)
                print(value)
            catch Err(error):
                return Err(error)
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('bad'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_try_handler_coerces_error_to_enclosing_result_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn source() -> Result[int32, int32]:
            return Err(7)

        fn compute() -> Result[int32, int64]:
            try:
                let value: int32 = try source()
                return Ok(value)
            catch Err(error):
                return Err(error)
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, int64] = compute()
            print(result == Err(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_try_handler_unifies_multiple_error_types(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn narrow() -> Result[int32, int32]:
            return Err(7)

        fn wide() -> Result[int32, int64]:
            return Err(8)

        fn compute() -> Result[int32, int64]:
            try:
                let first: int32 = try narrow()
                let second: int32 = try wide()
                return Ok(first + second)
            catch Err(error):
                return Err(error)
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, int64] = compute()
            print(result == Err(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_unhandled_try_coerces_error_to_enclosing_result_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn source() -> Result[int32, int32]:
            return Err(7)

        fn compute() -> Result[int32, int64]:
            try:
                let value: int32 = try source()
            finally:
                print('finally')
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, int64] = compute()
            print(result == Err(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_unhandled_try_releases_protected_managed_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let values: list[int32] = [7]
                let value: int32 = try Err('bad')
                return Ok(values.get(0))
            finally:
                print('finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('bad'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"
    compute_ir = _llvm_function((tmp_path / "build" / "program.ll").read_text(), "sigil__compute")
    if os.environ.get("SIGIL_STANDALONE_E2E"):
        # The native backend emits the finally inline on the propagation edge.
        edge = re.search(r"^try_err\d+:[^\n]*\n(?:  [^\n]*\n)*?^  ret [^\n]+", compute_ir, re.MULTILINE | re.DOTALL)
        assert edge is not None and "call void @sigil_print_string(" in edge.group()
        error_finally_ir = edge.group()
    else:
        error_finally_ir = compute_ir.split("try_finally_error:", 1)[1].split("try_merge:", 1)[0]
    assert re.search(r'call void @"?sigil_list_release"?\(', error_finally_ir)


def test_native_result_catch_body_error_does_not_reenter_same_catch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('first')
                return Ok(value)
            catch Err(error):
                let other: int32 = try Err('second')
                return Ok(other)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('second'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_error_in_catch_releases_catch_local_before_propagating(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('first')
                return Ok(value)
            catch Err(error):
                let values: list[int32] = [7]
                let next_value: int32 = try Err('second')
                return Ok(values.get(0) + next_value)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('second'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"
    compute_ir = _llvm_function((tmp_path / "build" / "program.ll").read_text(), "sigil__compute")
    assert re.search(r'call void @"?sigil_list_release"?\(', compute_ir)


def test_native_result_catch_error_runs_own_finally_before_outer_catch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                try:
                    let first: int32 = try Err('first')
                    return Ok(first)
                catch Err(error):
                    let second: int32 = try Err('second')
                    return Ok(second)
                finally:
                    print('inner finally')
            catch Err(error):
                print('outer catch')
                return Ok(0)
            finally:
                print('outer finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "inner finally\nouter catch\nouter finally\ntrue\n"


def test_native_return_through_inner_handler_runs_outer_finally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                try:
                    let value: int32 = try Err('bad')
                    return Ok(value)
                catch Err(error):
                    return Ok(1)
            finally:
                print('outer finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "outer finally\ntrue\n"


def test_native_three_level_return_runs_outer_finally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                try:
                    try:
                        return Ok(1)
                    finally:
                        print('inner finally')
                catch Err(error):
                    return Err(error)
            finally:
                print('outer finally')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "inner finally\nouter finally\ntrue\n"


def test_native_result_catch_as_binding_can_rethrow_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('first')
                return Ok(value)
            catch as error:
                return Err(error)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('first'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_catch_pattern_alias_binds_error_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('first')
                return Ok(value)
            catch Err(error) as failure:
                return Err(failure)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('first'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_wildcard_catch_alias_binds_error_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('first')
                return Ok(value)
            catch _ as failure:
                return Err(failure)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Err('first'))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_catch_matches_alternatives_on_error_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('second')
                return Ok(value)
            catch Err('first') or Err('second'):
                return Ok(7)
            catch _:
                return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_catch_matches_literal_error_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch 'bad':
                return Ok(7)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_statement_is_supported_in_main(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> Result[None, PipelineError]:
            try:
                print('body')
            finally:
                print('finally')
            return Ok(None)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "body\nfinally\n"


def test_native_finally_only_try_supports_none_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            try:
                print('body')
            finally:
                print('finally')
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "body\nfinally\n"


def test_native_bare_return_runs_finally_in_none_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> None:
            try:
                return
            finally:
                print('finally')

        fn main() -> None:
            let _ = compute()
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\n"


def test_native_nested_returns_run_all_finally_blocks(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                try:
                    return Ok(1)
                finally:
                    print('inner')
            finally:
                print('outer')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "inner\nouter\ntrue\n"


def test_native_continue_runs_all_finally_blocks(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[None, string]:
            for count in range(2):
                try:
                    try:
                        continue
                    finally:
                        print('inner')
                finally:
                    print('outer')
            return Ok(None)

        fn main() -> None:
            let result: Result[None, string] = compute()
            print(result == Ok(None))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "inner\nouter\ninner\nouter\ntrue\n"


def test_native_loop_exit_inside_outer_try_defers_outer_finally(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[None, string]:
            try:
                for count in range(2):
                    try:
                        break
                    finally:
                        print('inner')
                print('after loop')
            finally:
                print('outer')
            return Ok(None)

        fn main() -> None:
            let result: Result[None, string] = compute()
            print(result == Ok(None))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "inner\nafter loop\nouter\ntrue\n"


@pytest.mark.parametrize("terminal", ["break", "continue"])
def test_native_three_nested_finally_blocks_run_for_loop_exit(tmp_path: Path, terminal: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn compute() -> Result[None, string]:
            for count in range(1):
                try:
                    try:
                        try:
                            {terminal}
                        finally:
                            print('inner')
                    finally:
                        print('middle')
                finally:
                    print('outer')
            return Ok(None)

        fn main() -> None:
            let result: Result[None, string] = compute()
            print(result == Ok(None))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "inner\nmiddle\nouter\ntrue\n"


def test_native_break_finally_can_use_loop_local_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[None, string]:
            for count in range(1):
                let values: list[int32] = [7]
                try:
                    break
                finally:
                    print(values.get(0))
            return Ok(None)

        fn main() -> None:
            let result: Result[None, string] = compute()
            print(result == Ok(None))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\ntrue\n"


def test_native_catch_return_does_not_release_skipped_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                let values: list[int32] = [7]
                return Ok(values.get(0))
            catch Err(error):
                return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_catch_return_releases_managed_locals_created_before_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let values: list[int32] = [7]
                let value: int32 = try Err('bad')
                return Ok(values.get(0))
            catch Err(error):
                return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(0))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"
    compute_ir = _llvm_function((tmp_path / "build" / "program.ll").read_text(), "sigil__compute")
    if os.environ.get("SIGIL_STANDALONE_E2E"):
        # The protected scope is cleaned up before branching to the catch.
        edge = re.search(
            r"^try_err\d+:[^\n]*\n(?:  [^\n]*\n)*?^  br label %try_catch\d+", compute_ir, re.MULTILINE | re.DOTALL
        )
        assert edge is not None
        catch_ir = edge.group()
    else:
        catch_ir = compute_ir.split("try_catch_0:", 1)[1].split("try_next_catch_0:", 1)[0]
    assert re.search(r'call void @"?sigil_list_release"?\(', catch_ir)


def test_native_catch_fallthrough_does_not_release_skipped_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                let skipped: list[int32] = [7]
            catch Err(error):
                print('recovered')
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "recovered\ntrue\n"


def test_native_catch_fallthrough_does_not_release_skipped_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
            catch Err(error):
                print('recovered')
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "recovered\ntrue\n"


def test_native_catch_fallthrough_does_not_release_skipped_local_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                fn helper() -> int32:
                    return 2
            catch Err(error):
                print('recovered')
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "recovered\ntrue\n"


def test_native_return_runs_finally_before_releasing_managed_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            let values: list[int32] = [7]
            try:
                return Ok(1)
            finally:
                print(values.get(0))

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(1))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\ntrue\n"


def test_native_break_finally_reads_loop_local_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            for count in range(1):
                let values: list[int32] = [7]
                try:
                    break
                finally:
                    print(values.get(0))
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\nfalse\n"


def test_native_break_finally_reads_loop_local_result(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            for count in range(1):
                let wrapped: Result[list[int32], string] = Ok([7])
                try:
                    break
                finally:
                    print(wrapped == Ok([7]))
            return Ok(0)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            print(result == Ok(7))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\nfalse\n"


def test_native_result_break_runs_finally_before_leaving_loop(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[None, string]:
            loop true:
                try:
                    break
                finally:
                    print('finally')
            return Ok(None)

        fn main() -> None:
            let result: Result[None, string] = compute()
            print(result == Ok(None))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "finally\ntrue\n"


def test_native_result_managed_success_payload_survives_try(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[list[int32], string]:
            return Ok([1, 2])

        fn compute() -> Result[list[int32], string]:
            let values: list[int32] = try parse()
            return Ok(values)

        fn main() -> None:
            let result: Result[list[int32], string] = compute()
            let expected: Result[list[int32], string] = Ok([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_managed_local_survives_recovered_catch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[list[int32], string]:
            let values: list[int32] = [1, 2]
            try:
                let parsed: int32 = try parse()
                return Ok(values)
            catch Err(error):
                return Ok(values)

        fn main() -> None:
            let result: Result[list[int32], string] = compute()
            let expected: Result[list[int32], string] = Ok([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("constructor", "expected"),
    [("Ok(7)", "Ok(7)"), ("Err(7)", "Err(7)")],
)
def test_native_result_coerces_both_arms(tmp_path: Path, constructor: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn source() -> Result[int32, int32]:
            return {constructor}

        fn target() -> Result[int64, int64]:
            return source()

        fn main() -> None:
            let result: Result[int64, int64] = target()
            let expected: Result[int64, int64] = {expected}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("constructor", "expected"),
    [("Ok(7)", "7"), ("Err('bad')", "-1")],
)
def test_native_result_match_selects_tag_and_payload(tmp_path: Path, constructor: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn classify(value: Result[int32, string]) -> int32:
            return match value:
                Ok(number) => number
                Err(error) => -1
                _ => -2

        fn main() -> None:
            print(classify({constructor}))
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{expected}\n"


@pytest.mark.parametrize(
    ("constructor", "expected"),
    [("Ok(7)", "Ok(7)"), ("Err(7)", "Err(7)")],
)
def test_native_result_coerces_arms_inside_option(tmp_path: Path, constructor: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn source() -> Option[Result[int32, int32]]:
            return {constructor}

        fn target() -> Option[Result[int64, int64]]:
            return source()

        fn main() -> None:
            let result: Option[Result[int64, int64]] = target()
            let expected: Option[Result[int64, int64]] = {expected}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_inside_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Ok(7)

        fn compute(flag: bool) -> Result[int32, string]:
            if flag:
                let value: int32 = try parse()
                return Ok(value + 1)
            return Err('fallback')

        fn main() -> None:
            let result: Result[int32, string] = compute(true)
            let expected: Result[int32, string] = Ok(8)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_error_inside_branch_propagates(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute(flag: bool) -> Result[int32, string]:
            if flag:
                let value: int32 = try parse()
                print(99)
                return Ok(value)
            return Err('fallback')

        fn main() -> None:
            let result: Result[int32, string] = compute(true)
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_inside_loop_propagates_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            let remaining: int32 = 2
            loop remaining > 0:
                let value: int32 = try parse()
                remaining -= 1
                return Ok(value)
            return Err('fallback')

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_succeeds_across_loop_iterations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Ok(1)

        fn compute() -> Result[int32, string]:
            let remaining: int32 = 2
            let total: int32 = 0
            loop remaining > 0:
                total += try parse()
                remaining -= 1
            return Ok(total)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Ok(2)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("field_type", "constructor"),
    [("Result[list[int32], string]", "Ok([1, 2])"), ("Result[int32, list[int32]]", "Err([1, 2])")],
)
def test_native_result_record_copy_preserves_managed_arm(tmp_path: Path, field_type: str, constructor: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        record Box:
            value: {field_type}

        fn main() -> None:
            let box: Box = Box {{ value: {constructor} }}
            let copy: Box = box
            let expected: Box = Box {{ value: {constructor} }}
            print(copy == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_managed_error_payload_survives_try(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, list[int32]]:
            return Err([1, 2])

        fn compute() -> Result[int32, list[int32]]:
            let value: int32 = try parse()
            return Ok(value)

        fn main() -> None:
            let result: Result[int32, list[int32]] = compute()
            let expected: Result[int32, list[int32]] = Err([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_direct_try_err_uses_contextual_type(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = try Err('bad')
            return Ok(value)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_direct_try_ok_returns_success(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = try Ok(7)
            return Ok(value + 1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Ok(8)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_discarded_try_err_propagates(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            try parse()
            print(99)
            return Ok(1)

        fn main() -> None:
            let result: Result[int32, string] = compute()
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_equality_distinguishes_tags(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let ok: Result[int32, int32] = Ok(1)
            let error: Result[int32, int32] = Err(1)
            print(ok != error)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_typeops_work_in_list_payloads(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let ok: Result[int32, string] = Ok(1)
            let error: Result[int32, string] = Err('bad')
            let values: list[Result[int32, string]] = [ok, error]
            let first: Result[int32, string] = values.get(0)
            let expected: Result[int32, string] = Ok(1)
            print(first == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize("constructor", ["Ok(7)", "Err(7)"])
def test_native_result_try_coerces_payloads(tmp_path: Path, constructor: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn parse() -> Result[int32, int32]:
            return {constructor}

        fn compute() -> Result[int64, int64]:
            let value: int64 = try parse()
            return Ok(value)

        fn main() -> None:
            let result: Result[int64, int64] = compute()
            let expected: Result[int64, int64] = {constructor}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_try_local_managed_success_survives_cleanup(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[list[int32], string]:
            return Ok([1, 2])

        fn compute() -> Result[list[int32], string]:
            let result: Result[list[int32], string] = parse()
            let value: list[int32] = try result
            return Ok(value)

        fn main() -> None:
            let result: Result[list[int32], string] = compute()
            let expected: Result[list[int32], string] = Ok([1, 2])
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_lambda_releases_managed_parameter_on_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn parse() -> Result[int32, string]:
            return Err('bad')

        fn main() -> None:
            let operation: Callable[list[int32], Result[int32, string]] = lambda values: list[int32] -> Result[int32, string] => try parse()
            let result: Result[int32, string] = operation([1])
            let expected: Result[int32, string] = Err('bad')
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_hash_works_in_set_and_map_keys(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let first: Result[int32, string] = Ok(1)
            let second: Result[int32, string] = Err('bad')
            let unique: set[Result[int32, string]] = {first, first, second}
            let values: map[Result[int32, string], int32] = {first: 7, second: 9}
            print(len(unique) == 2)
            print(values.get(first, 0) == 7)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\ntrue\n"


@pytest.mark.parametrize(
    ("constructor", "field_type"),
    [("Ok(1)", "Result[int32, string]"), ("Err('bad')", "Result[int32, string]")],
)
def test_native_result_record_default_is_contextualized(tmp_path: Path, constructor: str, field_type: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        record Box:
            value: {field_type} = {constructor}

        fn main() -> None:
            let box: Box = Box {{}}
            let expected: Box = Box {{ value: {constructor} }}
            print(box == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("parse_result", "expected"),
    [("Ok(7)", "Ok(7)"), ("Err('bad')", "Err('bad')")],
)
def test_native_result_try_lambda_invocation(tmp_path: Path, parse_result: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn parse() -> Result[int32, string]:
            return {parse_result}

        fn main() -> None:
            let operation: Callable[int32, Result[int32, string]] = lambda value: int32 -> Result[int32, string] => try parse()
            let result: Result[int32, string] = operation(0)
            let expected: Result[int32, string] = {expected}
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_native_result_lambda_constructor_uses_declared_return_context(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
        fn main() -> None:
            let operation: Callable[int32, Result[int32, string]] = lambda value: int32 -> Result[int32, string] => Ok(1)
            let result: Result[int32, string] = operation(0)
            let expected: Result[int32, string] = Ok(1)
            print(result == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


@pytest.mark.parametrize(
    ("result_type", "initial", "replacement"),
    [
        ("Result[list[int32], string]", "Ok([1])", "Ok([2])"),
        ("Result[int32, list[int32]]", "Err([1])", "Err([2])"),
    ],
)
def test_native_result_managed_overwrite(tmp_path: Path, result_type: str, initial: str, replacement: str) -> None:
    result = run_program(
        tmp_path,
        f"""
        fn main() -> None:
            let value: {result_type} = {initial}
            value := {replacement}
            let expected: {result_type} = {replacement}
            print(value == expected)
        """,
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "true\n"


def test_result_local_after_a_try_that_fails(tmp_path: Path) -> None:
    # docs/examples/03-advanced/17-result-and-try.sl: the `finally` path releases locals that were never assigned.
    run_with_asan(
        tmp_path,
        """fn parse(text: string) -> Result[string, string]:
    return text.contains('z') ? Err(`bad {text}`) : Ok(`{text}!`)

fn relay(text: string) -> Result[string, string]:
    try:
        let first: string = try parse(text)
        let second: Result[string, string] = parse(first)
        return Ok(try parse('z'))
    catch error:
        return Err(error)
    finally:
        print('left')

fn main() -> None:
    for text in ['a', 'z']:
        match relay(text):
            Ok(value) => print(value)
            Err(error) => print(error)
""",
        "left\nbad z\nleft\nbad z\n",
    )


def test_what_gives_a_none_runs_before_ok_and_err(tmp_path: Path) -> None:
    """`Ok(try f())` ends with the error of f, also when f has no value to give."""
    source = """effect Ask:
    fn ask(name: string) -> None:
        ...

fn save(fails: bool) -> Result[None, string]:
    print('save')
    return fails ? Err('full') : Ok(None)

fn note(text: string) -> None:
    print(text)

fn passed_on(fails: bool) -> Result[None, string]:
    return Ok(try save(fails))

fn written() -> Result[None, string]:
    return Ok(note('ok'))

fn refused() -> Result[int32, None]:
    return Err(note('err'))

fn asked() -> Result[None, string] & {Ask}:
    return Ok(perform Ask.ask('Ana'))

async fn waited(fails: bool) -> Result[None, string]:
    return save(fails)

async fn passed_later(fails: bool) -> Result[None, string]:
    return Ok(try await waited(fails))

async fn main() -> None:
    print(passed_on(true))
    print(passed_on(false))
    print(written())
    print(refused())
    print(await passed_later(true))
    let answer = handle asked():
        effect Ask.ask(name):
            print(name)
            return resume None
    print(answer)
"""
    result = run_program(tmp_path, source)
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "save\nErr(full)\nsave\nOk(None)\nok\nOk(None)\nerr\nErr(None)\nsave\nErr(full)\nAna\nOk(None)\n"
    )
