"""Result recovery inside an effectful function continuation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("handler", "expected"), [("resume 3", "first\nfirst\n3\n"), ("abort 7", "first\n7\n")])
def test_finally_captures_destructuring_before_effect(tmp_path: Path, handler: str, expected: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: earlier bindings survive cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    try:
        let (first, second) = ('first', 'second')
        return perform Choice.pick()
    finally:
        print(first)
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize("pattern", ["", " Err(error)"])
def test_effectful_function_supports_catch_forms(tmp_path: Path, pattern: str) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: Result recovery.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked)
    catch{pattern}:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Err('bad')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "9\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "3\n"), ("Err('bad')", "9\n")])
def test_effectful_function_recovers_result_from_perform(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked + 1)
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("Ok(2)", "3\n"), ("Err('bad')", "9\n"), ("Err('other')", "11\n")],
)
def test_effectful_function_selects_result_catch_arm(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked + 1)
    catch 'bad':
        return Ok(9)
    catch _:
        return Ok(11)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_catch_keeps_managed_result_for_each_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[string, string]:
        ...

fn choose() -> Result[string, string] & {Choice}:
    try:
        let picked: string = try perform Choice.pick()
        return Ok(picked)
    catch _:
        return Ok('fallback')

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.pick():
            let first: Result[string, string] = resume Ok('first')
            let second: Result[string, string] = resume Err('bad')
            return first
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "first\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "success\n5\n"), ("Err('bad')", "failure\n3\n")])
def test_effectful_function_catch_preserves_prefix_and_branch_statements(
    tmp_path: Path, answer: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    let prefix: int32 = 3
    try:
        let picked: int32 = try perform Choice.pick()
        print('success')
        return Ok(prefix + picked)
    catch _:
        print('failure')
        return Ok(prefix)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_catch_can_suspend_during_recovery(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...
    fn recover() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = try perform Choice.pick()
        print('success')
        return Ok(picked)
    catch _:
        let recovered: int32 = perform Choice.recover()
        return Ok(recovered)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Err('bad')
        effect Choice.recover() => resume 7
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "7\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "3\n"), ("Err('bad')", "9\n"), ("Err('other')", "other\n")])
def test_effectful_function_catch_propagates_unmatched_error(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked + 1)
    catch 'bad':
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        Err(error) => print(error)
        _ => print('unexpected')
""",
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "3\n"), ("Err('bad')", "9\n"), ("Err('other')", "other\n")])
def test_selective_catch_with_terminal_try_binding(tmp_path: Path, answer: str, expected: str) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: unmatched errors propagate after empty success tails.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try perform Choice.pick()
    catch 'bad':
        return Ok(9)
    return Ok(3)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        Err(error) => print(error)
        _ => print('unexpected')
""",
        expected,
    )


def test_cps_try_success_releases_set_local(tmp_path: Path) -> None:
    # docs/examples/04-expert/20b-effects-result-catch.sl: success path preserves managed tracking.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    perform Choice.pick()
    let outcome: Result[int32, string] = perform Choice.read()
    let values: set[int32] = {1, 2}
    let picked: int32 = try outcome
    return Ok(picked + int32(len(values)))

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume 0
        effect Choice.read() => resume Ok(3)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "5\n",
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("Ok(2)", "cleanup\ncleanup\n2\n"), ("Err('bad')", "cleanup\ncleanup\n9\n")],
)
def test_effectful_function_catch_and_finally_run_per_clone(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked)
    catch _:
        return Ok(9)
    finally:
        print('cleanup')

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_catch_and_finally_keep_multishot_managed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[string, string]:
        ...

fn choose() -> Result[string, string] & {Choice}:
    try:
        let picked: string = try perform Choice.pick()
        return Ok(picked)
    catch _:
        return Ok('fallback')
    finally:
        print('cleanup')

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.pick():
            let first: Result[string, string] = resume Ok('first')
            let second: Result[string, string] = resume Err('bad')
            return first
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "cleanup\ncleanup\ncleanup\nfirst\n",
    )


def test_effectful_function_catch_keeps_managed_error_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked)
    catch _ as failure:
        print(failure)
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Err('bad')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "bad\n9\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "5\n"), ("Err('bad')", "9\n")])
def test_effectful_function_catches_error_from_second_try(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let first: int32 = try Ok(3)
        let second: int32 = try perform Choice.pick()
        return Ok(first + second)
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_catch_skips_later_perform_after_first_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let first: int32 = try Err('early')
        let second: int32 = try perform Choice.pick()
        return Ok(first + second)
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => abort Err('unexpected')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "9\n",
    )


def test_effectful_function_catches_error_after_three_try_bindings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let first: int32 = try Ok(2)
        let second: int32 = try Ok(3)
        let third: int32 = try perform Choice.pick()
        return Ok(first + second + third)
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(4)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "9\n",
    )


def test_effectful_function_catch_normalizes_nested_perform_in_recovery(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...
    fn recover() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked)
    catch _:
        return Ok(perform Choice.recover())

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Err('bad')
        effect Choice.recover() => resume 7
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "7\n",
    )


def test_effectful_function_catch_finally_captures_outer_managed_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let label: string = 'owned'
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked)
    catch _:
        return Ok(9)
    finally:
        print(label)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "owned\nowned\n2\n",
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "5\n"), ("false", "0\n")])
def test_effectful_function_catch_inside_conditional(tmp_path: Path, flag: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose(flag: bool) -> Result[int32, string] & {{Choice}}:
    if flag:
        try:
            let picked: int32 = try perform Choice.pick()
            return Ok(picked + 3)
        catch _:
            return Ok(9)
    else:
        return Ok(0)

fn main() -> None:
    let result: Result[int32, string] = handle choose({flag}):
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "2\n"), ("Err('bad')", "9\n")])
def test_effectful_function_catch_continues_after_try(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    let selected: int32 = 0
    try:
        let picked: int32 = try perform Choice.pick()
        selected := picked
    catch _:
        selected := 9
    return Ok(selected)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


@pytest.mark.parametrize(
    ("statement", "answer", "expected"),
    [
        ("let picked: int32 = try perform Choice.pick()", "Ok(2)", "after\n"),
        ("let picked: int32 = try perform Choice.pick()", "Err('bad')", "caught\nafter\n"),
        ("print(try perform Choice.pick())", "Ok(2)", "2\nafter\n"),
        ("print(try perform Choice.pick())", "Err('bad')", "caught\nafter\n"),
        ("selected := try perform Choice.pick()", "Ok(2)", "after\n"),
        ("selected := try perform Choice.pick()", "Err('bad')", "caught\nafter\n"),
    ],
)
def test_effectful_catch_handles_try_at_end_of_block(
    tmp_path: Path, statement: str, answer: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: catch handles try in eager statement expressions.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    let selected: int32 = 0
    try:
        {statement}
    catch _:
        print('caught')
    print('after')
    return Ok(selected)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
""",
        expected,
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "cleanup\ncleanup\n5\n"), ("false", "0\n")])
def test_effectful_function_catch_finally_in_selected_branch(tmp_path: Path, flag: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose(flag: bool) -> Result[int32, string] & {{Choice}}:
    if flag:
        try:
            let picked: int32 = try perform Choice.pick()
            return Ok(picked + 3)
        catch _:
            return Ok(9)
        finally:
            print('cleanup')
    else:
        return Ok(0)

fn main() -> None:
    let result: Result[int32, string] = handle choose({flag}):
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_nested_finally_unwinds_inside_out_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        try:
            let picked: int32 = try perform Choice.pick()
            return Ok(picked)
        catch _:
            return Ok(9)
        finally:
            print('inner')
    finally:
        print('outer')

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "inner\nouter\ninner\nouter\n2\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "5\n"), ("Err('bad')", "9\n")])
def test_effectful_function_catches_result_from_effectful_call(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn source() -> Result[int32, string] & {{Choice}}:
    return perform Choice.pick()

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        let picked: int32 = try source()
        return Ok(picked + 3)
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_nested_finally_retains_managed_captures(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[string, string]:
        ...

fn choose() -> Result[string, string] & {Choice}:
    let outer: string = 'outer'
    try:
        let inner: string = 'inner'
        try:
            let picked: string = try perform Choice.pick()
            return Ok(picked)
        catch _:
            return Ok('fallback')
        finally:
            print(inner)
    finally:
        print(outer)

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.pick() => resume Ok('chosen')
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "inner\nouter\ninner\nouter\nchosen\n",
    )


@pytest.mark.parametrize(
    ("answer", "expected"), [("Ok(2)", "cleanup\ncleanup\n2\n"), ("Err('bad')", "cleanup\ncleanup\n9\n")]
)
def test_effectful_function_catch_finally_continues_after_try(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    let selected: int32 = 0
    try:
        let picked: int32 = try perform Choice.pick()
        selected := picked
    catch _:
        selected := 9
    finally:
        print('cleanup')
    return Ok(selected)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_finally_does_not_repeat_after_later_suspension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...
    fn extra() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let selected: int32 = 0
    try:
        let picked: int32 = try perform Choice.pick()
        selected := picked
    catch _:
        selected := 9
    finally:
        print('cleanup')
    let extra: int32 = perform Choice.extra()
    return Ok(selected + extra)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
        effect Choice.extra() => resume 3
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "cleanup\ncleanup\n5\n",
    )


def test_effectful_function_nonterminal_finally_keeps_managed_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[string, string] & {Choice}:
    let label: string = 'owned'
    try:
        let picked: int32 = try perform Choice.pick()
        print(picked)
    catch _:
        print('failure')
    finally:
        print(label)
    return Ok(label)

fn main() -> None:
    let result: Result[string, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "2\nowned\nowned\nowned\n",
    )


@pytest.mark.parametrize(("initial", "expected"), [("Err('early')", "early\n"), ("Ok(1)", "cleanup\ncleanup\n3\n")])
def test_effectful_function_prefix_try_enters_finally_only_on_success(
    tmp_path: Path, initial: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let selected: int32 = try INITIAL
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(selected + picked)
    catch _:
        return Ok(9)
    finally:
        print('cleanup')

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        Err(error) => print(error)
        _ => print('unexpected')
""".replace("INITIAL", initial),
        expected,
    )


@pytest.mark.parametrize(("flag", "expected"), [("true", "cleanup\ncleanup\n2\n"), ("false", "0\n")])
def test_effectful_function_nonterminal_finally_in_conditional(tmp_path: Path, flag: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose(flag: bool) -> Result[int32, string] & {{Choice}}:
    let selected: int32 = 0
    if flag:
        try:
            let picked: int32 = try perform Choice.pick()
            selected := picked
        catch _:
            selected := 9
        finally:
            print('cleanup')
    return Ok(selected)

fn main() -> None:
    let result: Result[int32, string] = handle choose({flag}):
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )


def test_effectful_function_catch_finally_runs_per_loop_iteration(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let total: int32 = 0
    for index in 0..2:
        try:
            let picked: int32 = try perform Choice.pick()
            total := total + picked
        catch _:
            total := total + 9
        finally:
            print('cleanup')
    return Ok(total)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "cleanup\ncleanup\ncleanup\ncleanup\n4\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 2", "cleanup\n2\n"),
        (
            "let first = resume 2\n            let second = resume 3\n            return first + second",
            "cleanup\ncleanup\n5\n",
        ),
        ("abort 7", "7\n"),
    ],
)
def test_effectful_named_range_with_return_in_finally_scope(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn calculate() -> int32 & {Choice}:
    let picked = perform Choice.next()
    let values = 0..2
    for value in values:
        try:
            return picked
        finally:
            print('cleanup')
    return 0
fn main() -> None:
    let result: int32 = handle calculate():
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_effectful_function_finally_runs_before_break_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    for index in 0..2:
        try:
            let picked: int32 = try perform Choice.pick()
            break
        catch _:
            break
        finally:
            print('cleanup')
    print('after')
    return Ok(7)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "cleanup\nafter\ncleanup\n7\n",
    )


def test_effectful_function_finally_runs_before_continue(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    for index in 0..2:
        try:
            let picked: int32 = try perform Choice.pick()
            continue
        catch _:
            continue
        finally:
            print('cleanup')
        print('unexpected')
    print('after')
    return Ok(7)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "cleanup\ncleanup\nafter\ncleanup\ncleanup\n7\n",
    )


def test_effectful_function_nested_nonterminal_finally_keeps_outer_cleanup(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let selected: int32 = 0
    try:
        try:
            let picked: int32 = try perform Choice.pick()
            selected := picked
        catch _:
            selected := 9
        finally:
            print('inner')
        print('middle')
    finally:
        print('outer')
    return Ok(selected)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "inner\nmiddle\nouter\ninner\nouter\n2\n",
    )


def test_effectful_function_nested_finally_survives_later_outer_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[int32, string]:
        ...
    fn extra() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    let selected: int32 = 0
    try:
        try:
            let picked: int32 = try perform Choice.pick()
            selected := picked
        catch _:
            selected := 9
        finally:
            print('inner')
        let extra: int32 = perform Choice.extra()
        print(extra)
    finally:
        print('outer')
    return Ok(selected)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
        effect Choice.extra() => resume 3
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "inner\n3\nouter\nouter\ninner\nouter\n2\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("Ok(2)", "3\n"), ("Err('bad')", "9\n")])
def test_effectful_function_catches_try_nested_in_return(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {{Choice}}:
    try:
        return Ok(1 + try perform Choice.pick())
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume {answer}
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        expected,
    )
