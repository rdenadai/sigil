"""Check the witnesses emitted by the standalone analyzer for partial matches."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check


DECLARATIONS = """enum Light:
    Red
    Green
record Pair:
    left: Light
    right: bool
enum Val[T]:
    Num { value: int32 } -> Val[int32]
    Truth { yes: bool } -> Val[bool]
    Less { inner: Val[T] }
"""


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("subject", "arms", "witness"),
    [
        ("tuple[Light, bool]", ["(Red, _)", "(_, true)"], "(Green, false)"),
        ("Pair", ["Pair { left: Red }", "Pair { right: true }"], "Pair { left: Green, right: false }"),
        ("Result[bool, Light]", ["Ok(true)", "Ok(false) if 1 > 2", "Err(_)"], "Ok(false)"),
        ("Option[bool]", ["None", "true"], "false"),
        ("tuple[Val[T], Val[T]]", ["(Num, Num)", "(Less, _)", "(_, Less)"], "(Truth, Truth)"),
    ],
)
def test_native_coverage_suggests_a_missing_arm(
    native_codegen: Path, tmp_path: Path, subject: str, arms: list[str], witness: str
) -> None:
    def check(patterns: list[str]) -> list[dict]:
        generic = "[T]" if "Val[T]" in subject else ""
        source = DECLARATIONS + f"fn inspect{generic}(value: {subject}) -> int32:\n    return match value:\n"
        source += "".join(f"        {pattern} => {index}\n" for index, pattern in enumerate(patterns))
        (tmp_path / "main.sl").write_text(source)
        result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
        return json.loads(result.stdout)["diagnostics"]

    (error,) = check(arms)
    assert error["code"] == "E0320"
    assert error["note"].endswith(witness)
    assert error["help"] == f"Add an arm such as `{witness} => ...`, or a final `_` arm"
    assert check([*arms, witness]) == []


@pytest.mark.e2e
@pytest.mark.parametrize("kind", ["int64", "bool", "list[string]"])
def test_native_hash_checks_only_possible_variants(native_codegen: Path, tmp_path: Path, kind: str) -> None:
    (tmp_path / "main.sl").write_text(
        f"""import std.concurrent.worker as worker
enum Expr[T]:
    Num {{ value: int64 }} -> Expr[int64]
    Names {{ names: list[string] }} -> Expr[list[string]]
    Wait {{ task: worker.Worker[int64] }} -> Expr[bool]
    Pair {{ left: Expr[T], right: Expr[T] }}
let seen: set[Expr[{kind}]] = {{}}
"""
    )
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if kind == "int64":
        assert errors == []
    else:
        (error,) = errors
        subject = "Expr[bool]" if kind == "bool" else "list[string]"
        assert (error["code"], error["message"]) == ("E0305", f"Set element type '{subject}' is not hashable")


@pytest.mark.e2e
def test_named_type_before_variant_keeps_indexed_projection(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Point:
    x: int32
enum Box[T]:
    Full { item: T }
fn main() -> None:
    let points = any(Point { x: 7 }, Point { x: 8 })
    let i = 0
    let box = Box[Point].Full { item: Point { x: 7 } }
    print(points[i].x)
    print(box)
"""
    )
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)["diagnostics"] == []


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("body", "message", "position"),
    [
        (
            "    let (_, ...rest) = items\n    let a: Items = rest ?? items\n    return a",
            "Cannot assign tuple[int32, ...] to Items",
            (4, 9),
        ),
        (
            "    return match items:\n        (...rest,) => rest",
            "Cannot use tuple[int32, ...] as Items without a check",
            (4, 23),
        ),
    ],
)
def test_variadic_tuple_rest_needs_its_own_refinement_check(
    native_codegen: Path, tmp_path: Path, body: str, message: str, position: tuple[int, int]
) -> None:
    (tmp_path / "main.sl").write_text(
        f"type Items = tuple[int32, ...] where len(value) == 2\nfn work(items: Items) -> Items:\n{body}\n"
    )
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    (error,) = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["message"]) == ("E0300", message)
    assert (error["line"], error["column"]) == position


@pytest.mark.parametrize(
    ("prefix", "value"),
    [
        ("", "lambda x: int32 -> int32 => x"),
        ("", "any(1, 2)"),
        ("", "1..3"),
        ("fn run() -> Iterator[int32]:\n    yield 1\n", "run()"),
        ("fn run() -> Result[int32, string]:\n    return Ok(1)\n", "run()"),
    ],
)
def test_inferred_union_checks_storage_at_list_literal(
    native_check_binary: Path, tmp_path: Path, prefix: str, value: str
) -> None:
    from tests.analyzer.purity.programs import errors

    source = prefix + f"fn main() -> None:\n    let mixed = ['a', {value}]\n"
    reference = errors(tmp_path, source)
    assert [code for code, _, _ in reference] == ["E0300"]
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["line"], d["message"]) for d in diagnostics] == reference
    assert diagnostics[0]["column"] == 17


@pytest.mark.parametrize(
    "statement",
    [
        "update := 2",
        "Counter := 2",
        "unknown = 2",
        "let _ = 2\n    let _: string = 'b'\n    const _ = 3",
        "match (None, 1):\n        (None, b) => print(b)\n        _ => print(1)",
    ],
)
def test_native_discard_and_assignment_targets(native_check_binary: Path, tmp_path: Path, statement: str) -> None:
    from tests.analyzer.purity.programs import errors

    source = f"""fn update() -> int32:
    return 1
class Counter:
    value: int32 = 0
fn main() -> None:
    {statement}
"""
    reference = errors(tmp_path, source)
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(d["code"], d["line"], d["message"]) for d in diagnostics] == reference


@pytest.mark.e2e
def test_native_flattens_union_keys_and_values(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        """fn main():
    let u: Union[int32, string] = 1
    let w: Union[bool, int32] = true
    let values = {u, w}
    let names = {'a': u, 'b': w}
    let counts = {u: 1, w: 2}
    print(values.len())
    print(names.len())
    print(counts.len())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\n2\n2\n", "")


@pytest.mark.parametrize("value", ["[1, None]", "{'a': None, 'b': 1}"])
def test_inferred_union_cannot_store_none(native_check_binary: Path, tmp_path: Path, value: str) -> None:
    (tmp_path / "main.sl").write_text(f"fn main():\n    let values = {value}\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    [error] = json.loads(result.stdout)["diagnostics"]
    assert error["code"] == "E0300"
    assert error["message"] == "Union cannot include None: Union[int32, none]"


@pytest.mark.parametrize(
    "source",
    [
        "protocol Named:\n    fn name(self) -> string\nenum E[T: Named]:\n    X -> E[int32]\n",
        "protocol Named:\n    fn name(self) -> string\nenum E[T: Named]:\n    X\nlet x = E[int32].X\n",
        *[
            "enum Shape:\n    Circle { radius: float64 }\n    Empty\nfn main():\n    " + statement + "\n"
            for statement in (
                "let s = Shape",
                "let s = Circle { radius: 1.0 }",
                "print(Shape.Circle { radius: 1.0 }.radius)",
                "let s: int32 = 3\n    let r = match s:\n        Shape.Empty => 1\n        _ => 2",
            )
        ],
    ],
)
def test_native_enum_diagnostics(native_check_binary: Path, tmp_path: Path, source: str) -> None:
    from tests.analyzer.purity.programs import errors

    expected = errors(tmp_path, source)
    assert expected
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    actual = json.loads(result.stdout)["diagnostics"]
    assert [(error["code"], error["line"], error["message"]) for error in actual] == expected


@pytest.mark.parametrize(
    ("kind", "arms"),
    [
        ("tuple[None, bool]", "(None, true) => 0\n        (_, false) => 1"),
        ("Option[tuple[None, int32]]", "(None, _) => 0\n        None => 1"),
    ],
)
def test_none_is_the_only_value_of_a_none_field(
    native_check_binary: Path, tmp_path: Path, kind: str, arms: str
) -> None:
    source = f"fn inspect(value: {kind}) -> int32:\n    return match value:\n        {arms}\n"
    (tmp_path / "main.sl").write_text(source)
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["diagnostics"] == []


@pytest.mark.e2e
def test_result_arms_close_nested_constructors_and_empty_payloads(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        """fn rows() -> Result[list[float64], string]:
    return Ok([1.5])
fn main():
    let n = 3
    let first = n > 1 ? Ok([]) : rows()
    let second = n > 1 ? (n > 2 ? Ok(1) : Ok(2)) : Err('a')
    let a: Result[list[float64], string] = first
    let b: Result[int32, string] = second
    print(a)
    print(b)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "Ok([])\nOk(1)\n", "")


@pytest.mark.e2e
def test_destructuring_narrows_only_proven_integer_expressions(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    source = """fn main():
    const source = 2
    let wide: int64 = 0
    let narrow: int8 = 0
    (wide, narrow) := (2147483648, source)
    print(wide)
    print(narrow)
    (narrow,) := (source + 1,)
    print(narrow)
    (narrow,) := (-source,)
    print(narrow)
"""
    entry = tmp_path / "main.sl"
    entry.write_text(source)
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2147483648\n2\n3\n-2\n", "")
    for invalid in ["let source = 2", "const source = 128"]:
        entry.write_text(source.replace("const source = 2", invalid))
        check = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
        assert check.returncode == 0, check.stderr
        assert json.loads(check.stdout)["diagnostics"][0]["code"] in {"E0300", "E0380"}


@pytest.mark.e2e
@pytest.mark.parametrize("expression", ["present ?? (self.value = value)", "receiver?.accept(self.value = value)"])
def test_optional_expression_does_not_guarantee_field_initialization(
    native_codegen: Path, tmp_path: Path, expression: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"""class Receiver:
    fn accept(self, value: int32) -> int32:
        return value

class Counter:
    value: int32
    fn new(value: int32, present: Option[int32], receiver: Option[Receiver]):
        let ignored = {expression}
""",
        encoding="utf-8",
    )
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    [issue] = json.loads(checked.stdout)["diagnostics"]
    assert (issue["code"], issue["line"], issue["message"]) == (
        "E0367",
        7,
        "Constructor does not initialize field(s): value",
    )


@pytest.mark.e2e
@pytest.mark.parametrize("operation", ["perform Log.write('a')", "tag()"])
def test_assert_reports_interpolated_effect_of_its_pattern_at_the_assertion(
    native_codegen: Path, tmp_path: Path, operation: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"""effect Log:
    fn write(message: string) -> string:
        ...

fn tag() -> string & {{Log}}:
    return perform Log.write('t')

fn logged() -> int32 & {{Log}}:
    assert 'a!' matches `{{{operation}}}`
    return 1
""",
        encoding="utf-8",
    )
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    [issue] = json.loads(checked.stdout)["diagnostics"]
    assert (issue["code"], issue["line"], issue["column"]) == ("E0375", 9, 5)


@pytest.mark.e2e
def test_none_uses_the_option_already_in_the_union(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        """fn choose(x: Option[int32], n: int32) -> None:
    let a = match n:
        0 => None
        1 => 'other'
        _ => x
    for item in [None, 'text', x, a]:
        match item:
            v: Option[int32] => print(v ?? 0)
            s: string => print(s)

fn main() -> None:
    choose(4, 0)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\ntext\n4\n0\n", "")


@pytest.mark.e2e
def test_nested_empty_lists_learn_from_siblings_and_fallbacks(native_codegen: Path, tmp_path: Path) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        """record Group[T]:
    rows: list[list[T]]
    sample: T

fn main() -> None:
    let n = 1
    let group = Group { rows: [[]], sample: 2 }
    let rows = [[n], ...[[]]]
    print(rows.get(1).len())
    print(group.rows.get(0).len())
    print((n == 1 ? None : []) ?? [n])
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0\n0\n[1]\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize("fallback", ["", "        _ => 4\n"], ids=["exhaustive", "with-fallback"])
def test_optional_gadt_arms_preserve_runtime_dispatch(native_codegen: Path, tmp_path: Path, fallback: str) -> None:
    from tests.frontend.test_native_objects import build_and_run

    (tmp_path / "main.sl").write_text(
        DECLARATIONS
        + """fn inspect[T](value: Option[Val[T]]) -> int32:
    return match value:
        None => 0
        Num: Val[T] => 1
        Truth { yes }: Val[T] => 2
        Less: Val[T] => 3
"""
        + fallback
        + """
fn main() -> None:
    let n: Option[Val[int32]] = Val.Num { value: 4 }
    let t: Option[Val[bool]] = Val.Truth { yes: true }
    let smaller: Option[Val[int32]] = Val.Less { inner: Val.Num { value: 3 } }
    let missing: Option[Val[int32]] = None
    print(inspect(n))
    print(inspect(t))
    print(inspect(smaller))
    print(inspect(missing))
"""
    )
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert json.loads(checked.stdout)["diagnostics"] == []
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n2\n3\n0\n", "")
