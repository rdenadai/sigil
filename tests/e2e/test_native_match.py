from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_match_expression_executes_or_range_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1 or 2 => 10
        3..=5 => 20
        _ => 30

fn main() -> int32:
    return classify(4)
""",
    )

    assert result.returncode == 20, result.stderr


def test_match_range_checks_inclusive_exclusive_boundaries(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1..3 => 10
        3..=5 => 20
        _ => 30

fn main() -> None:
    print(classify(1))
    print(classify(3))
    print(classify(5))
    print(classify(6))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "10\n20\n20\n30\n"


def test_match_statement_discards_arm_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: int32 = 2
    match value:
        1 => print(10)
        _ => print(20)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "20\n"


def test_match_guard_falls_through_at_runtime(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1 if false => 10
        1 => 20
        _ => 30

fn main() -> int32:
    return classify(1)
""",
    )

    assert result.returncode == 20, result.stderr


def test_match_guard_true_uses_pattern_binding(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: int32) -> int32:
    return match value:
        1 as number if number == 1 => 20
        _ => 30

fn main() -> int32:
    return classify(1)
""",
    )

    assert result.returncode == 20, result.stderr


def test_match_evaluates_subject_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn subject() -> int32:
    print(1)
    return 1

fn main() -> None:
    let result = match subject():
        1 => 10
        _ => 20
    print(result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n10\n"


def test_match_binds_from_selected_or_pattern(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: tuple[int32, int32]) -> int32:
    return match value:
        (1, number) or (number, 1) => number
        _ => 0

fn main() -> int32:
    return classify((7, 1))
""",
    )

    assert result.returncode == 7, result.stderr


def test_match_binds_from_first_or_pattern_alternative(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: tuple[int32, int32]) -> int32:
    return match value:
        (1, number) or (number, 1) => number
        _ => 0

fn main() -> int32:
    return classify((1, 7))
""",
    )

    assert result.returncode == 7, result.stderr


def test_match_tuple_and_struct_patterns_execute_structural_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Point:
    x: int32

    fn new(x: int32):
        self.x = x

fn tuple_classify(value: tuple[int32, int32]) -> int32:
    return match value:
        (1, number) => number
        _ => 0

fn point_classify(value: Point) -> int32:
    return match value:
        Point{x: 1} => 10
        _ => 20

fn point_value(value: Point) -> int32:
    return match value:
        Point{x} => x
        _ => 0

fn main() -> None:
    print(tuple_classify((1, 7)))
    print(tuple_classify((2, 7)))
    print(point_classify(Point(1)))
    print(point_classify(Point(2)))
    print(point_value(Point(7)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n0\n10\n20\n7\n"


def test_match_preserves_managed_result_ownership(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn choose(flag: bool, value: Box) -> Box:
    return match flag:
        true => value
        _ => value

fn main() -> None:
    let value = choose(true, Box('ok'))
    print(value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


def test_match_managed_results_use_selected_arm(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn choose(flag: bool) -> Box:
    return match flag:
        true => Box('yes')
        _ => Box('no')

fn main() -> None:
    let yes = choose(true)
    let no = choose(false)
    print(yes.value)
    print(no.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "yes\nno\n"


def test_match_complex_literal_executes_matching_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn classify(value: complex) -> int32:
    return match value:
        1i => 10
        _ => 20

fn main() -> int32:
    return classify(1i) + classify(2i)
""",
    )

    assert result.returncode == 30, result.stderr


def test_match_statement_does_not_release_borrowed_arm_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn main() -> None:
    let value = Box('ok')
    match true:
        true => value
        _ => value
    print(value.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


def test_match_releases_owned_managed_subject(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: string

    fn new(value: string):
        self.value = value

fn classify() -> int32:
    return match Box('x'):
        _ => 7

fn main() -> int32:
    return classify()
""",
    )

    assert result.returncode == 7, result.stderr


def test_match_numeric_literal_patterns_use_subject_type(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/14-match.sl
    result = run_program(
        tmp_path,
        """record R:
    n: int64
    f: float64

fn wide(n: int64) -> None:
    match n:
        0 => print('zero')
        -3 => print('minus three')
        5000000000 => print('big')
        -10..=-5 => print('low')
        1..=5 => print('small')
        _ => print('other')

fn tiny(n: int8) -> None:
    match n:
        -128 => print('min')
        127 => print('max')
        -1 => print('minus one')
        _ => print('other')

fn real(x: float64) -> None:
    match x:
        1.5 => print('one and half')
        -2.0 => print('minus two')
        3 => print('three')
        _ => print('other')

fn field(r: R) -> None:
    match r:
        R { n: -1, f: 0.5 } => print('both')
        R { n: 3 } => print('three')
        _ => print('other')

fn main() -> None:
    wide(0)
    wide(-3)
    wide(5000000000)
    wide(-7)
    wide(4)
    wide(9)
    tiny(int8(-128))
    tiny(int8(127))
    tiny(int8(-1))
    tiny(int8(2))
    real(1.5)
    real(-2.0)
    real(3.0)
    real(0.0)
    field(R { n: -1, f: 0.5 })
    field(R { n: 3, f: 1.0 })
    field(R { n: -1, f: 1.0 })
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split("\n")[:-1] == [
        "zero",
        "minus three",
        "big",
        "low",
        "small",
        "other",
        "min",
        "max",
        "minus one",
        "other",
        "one and half",
        "minus two",
        "three",
        "other",
        "both",
        "three",
        "other",
    ]


def test_match_wildcards_inside_patterns_before_the_last_arm(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/14-match.sl
    run_with_asan(
        tmp_path,
        """record Reading:
    value: Result[string, string]
    level: int32

fn read(n: int32) -> Result[string, string]:
    return n > 0 ? Ok(`v{n}`) : Err(`bad{n}`)

fn name[T, E](value: Result[T, E]) -> string:
    return match value:
        Ok(_) => 'ok'
        Err(_) => 'err'

fn main() -> None:
    for n in 0..4:
        match read(n):
            Ok(_) if n == 3 => print('three')
            Ok('v1') => print('one')
            Ok(_) => print('some')
            Err(e) => print(e)
        match (n, read(n)):
            (_, Err(_)) => print('tuple err')
            (1, _) => print('tuple one')
            (_, Ok(s)) => print(s)
            _ => print('none')
        match Reading { value: read(n), level: n }:
            Reading { value: Err(_), level: _ } => print('record err')
            Reading { value: _, level: 2 } => print('record two')
            _ if n == 3 => print('record three')
            _ => print('record')
        print(name(read(n)))
""",
        "bad0\ntuple err\nrecord err\nerr\n"
        "one\ntuple one\nrecord\nok\n"
        "some\nv2\nrecord two\nok\n"
        "three\nv3\nrecord three\nok\n",
    )


def test_match_final_wildcard_may_name_the_value_or_follow_alternatives(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/14-match.sl
    run_with_asan(
        tmp_path,
        """fn name[T](value: T) -> T:
    return match value:
        _ as same => same

fn main() -> None:
    for n in [1, 2]:
        print(match `v{n}`:
            'v1' => 'first'
            _ as other => other)
        match [`a{n}`]:
            [] => print('empty')
            ['a1'] or _ => print('list')
    print(name(`text{1}`))
""",
        "first\nlist\nv2\nlist\ntext1\n",
    )


def test_arms_without_a_value_in_a_none_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn g(n: int32) -> None:
    return match n:
        1 => print(`one {n}`)
        2 => None
        _ => g(1)
fn h(n: int32) -> None:
    match n:
        1 => None
        _ => print(2)
    return match n:
        1 => None
        _ => None
fn main() -> None:
    g(1)
    g(2)
    g(3)
    h(1)
    h(2)
""",
        "one 1\none 1\n2\n",
    )


def test_the_statement_after_a_block_value_runs_on_its_own(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Log:
    fn write(message: string) -> None:
        ...
fn work() -> int32 & {Log}:
    perform Log.write('a')
    return 7
fn main() -> None:
    let c = 1
    let (a, b) = (1, 2)
    let xs: list[int32] = []
    let v: int32 = match c:
        1 => 2
        _ => 3
    [xs, xs].get(0).append(3)
    let w: int32 = match c:
        1 => 4
        _ => 5
    -w
    let handled: int32 = handle work():
        effect Log.write(message) => resume None
    (a, b) := (b, a)
    let last: int32 = match a:
        1 => 0
        _ => match b:
            2 => 0
            _ => 9
    [last].append(1)
    print(`{v} {w} {xs} {handled} {a} {b} {last}`)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2 4 [3] 7 2 1 9\n"


# docs/examples/02-intermediate/12-modules.sl
MODULE = """export record Low:
    level: int32
export record High:
    level: int32
    name: string
export record Box[T]:
    item: T
export class Named:
    pub tag: string
    fn new(self, tag: string) -> None:
        self.tag = tag
"""


def test_a_pattern_names_a_type_through_its_module(tmp_path: Path) -> None:
    (tmp_path / "errs.sl").write_text(MODULE)
    source = """import errs
import errs as other
from errs import Box, High, Low
effect Ask:
    fn ask() -> Union[errs.Named, int32]:
        ...
fn level(v: Union[errs.Low, errs.High]) -> int32:
    return match v:
        errs.Low { level } => level
        other.High { level: n } => n + 1
fn maybe(v: Option[errs.Low]) -> int32:
    return match v:
        errs.Low { level: 3 } => 30
        errs.Low { level } => level
        _ => 0
fn failed(v: Result[int32, errs.Low]) -> int32:
    return match v:
        Ok(n) => n
        Err(errs.Low { level }) => level
        _ => 0
fn held(v: Union[errs.Box[string], int32]) -> string:
    return match v:
        errs.Box { item } => item
        _: int32 => 'number'
fn asked() -> string & {Ask}:
    return match perform Ask.ask():
        errs.Named { tag } => tag
        _: int32 => 'number'
fn main() -> None:
    print(level(Low { level: 1 }))
    print(level(High { level: 1, name: 'a' }))
    print(maybe(Low { level: 3 }))
    print(maybe(Low { level: 8 }))
    print(maybe(None))
    print(failed(Err(Low { level: 9 })))
    print(held(Box { item: `box{1}` }))
    print(handle asked():
        effect Ask.ask():
            print(resume errs.Named(`tag{1}`))
            return resume 2
    )
"""
    run_with_asan(tmp_path, source, "1\n2\n30\n8\n0\n9\nbox1\ntag1\nnumber\n")


@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        ("errs.Low", "error[E0376]: 'errs.Low' is a type, not a variant"),
        ("errs.Lew { level }", "Unknown type 'errs.Lew'"),
        ("errs.High { level }", "High"),
    ],
)
def test_a_pattern_with_another_name_of_a_module_is_rejected(tmp_path: Path, pattern: str, message: str) -> None:
    (tmp_path / "errs.sl").write_text(MODULE)
    source = f"import errs\nfn f(v: errs.Low) -> int32:\n    return match v:\n        {pattern} => 1\n        _ => 2\n"
    assert message in run_program(tmp_path, f"{source}\nfn main() -> None:\n    print(1)\n").stderr
