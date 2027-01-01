"""The lint rules: what each one reports, and the valid code it leaves alone."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.linter import LintDiagnostic, lint_source
from src.linter.config import LintConfig


def lint(tmp_path: Path, source: str) -> list[tuple[str | None, int | None]]:
    path = tmp_path / "main.sl"
    path.write_text(source)
    findings = lint_source(source, "main.sl", path, LintConfig())
    assert all(isinstance(finding, LintDiagnostic) for finding in findings), findings
    return [(finding.rule, finding.line) for finding in findings]  # type: ignore[attr-defined]


def test_unused_local_and_write_only_variables_are_reported(tmp_path: Path) -> None:
    source = (
        "fn main() -> None:\n"
        "    let unused = 1\n"
        "    let written = 0\n"
        "    written := 5\n"
        "    let read = 2\n"
        "    print(read)\n"
    )
    assert lint(tmp_path, source) == [("unused-variable", 2), ("unused-variable", 3)]


def test_unused_variable_message_and_span(tmp_path: Path) -> None:
    path = tmp_path / "main.sl"
    source = "fn main() -> None:\n    let count = 1\n"
    path.write_text(source)
    [finding] = lint_source(source, "main.sl", path, LintConfig())
    assert (str(finding), finding.code, finding.line, finding.column, finding.end_column) == (
        "unused variable `count`",
        "L0001",
        2,
        9,
        14,
    )


@pytest.mark.parametrize(
    "body",
    [
        "    let a = 1\n    let f = lambda n: int32 -> int32 => n + a\n    print(f(2))\n",
        "    let t = 5\n    print(`t is {t}`)\n",
        "    let total = 0\n    total := total + 1\n    print(total)\n",
        "    let base = 2\n    print(base |> double)\n",
        "    let p = Point { x: 1, y: 2 }\n    print(Point { ...p, x: 3 }.x)\n",
        "    let limit = 3\n    match 2:\n        1 => print(1)\n        n if n < limit => print(n)\n        _ => print(0)\n",
        "    let _skipped = 1\n    let _ = 2\n",
        "    for _ in 0..3:\n        print(1)\n",
        "    let (first, second) = (1, 2)\n    print(first + second)\n",
    ],
)
def test_uses_the_walk_can_see_are_not_reported(tmp_path: Path, body: str) -> None:
    prelude = (
        "record Point:\n    x: int32\n    y: int32\n\n"
        "fn double(value: int32) -> int32:\n    return value * 2\n\n"
        "fn main() -> None:\n"
    )
    assert lint(tmp_path, prelude + body) == []


def test_pattern_bindings_follow_the_variable_rules(tmp_path: Path) -> None:
    source = (
        "fn main() -> None:\n"
        "    let (first, _second) = (1, 2)\n"
        "    for index in 0..2:\n"
        "        print(1)\n"
        "    match (1, 2):\n"
        "        (1, n) => print(1)\n"
        "        (_, m) => print(m)\n"
    )
    assert lint(tmp_path, source) == [("unused-variable", 2), ("unused-variable", 3), ("unused-variable", 6)]


def test_a_name_in_the_pattern_of_a_loop_follows_the_variable_rules(tmp_path: Path) -> None:
    # Coverage program: docs/examples/01-basics/06b-loops-over-pairs.sl
    source = """fn main() -> None:
    for (name, age) in [('Ana', 31)]:
        print(name)
    for index, (_, age) in [('Ana', 31)]:
        print(`{index} {age}`)
"""
    assert lint(tmp_path, source) == [("unused-variable", 2)]


def test_exported_module_names_and_parameters_are_never_unused(tmp_path: Path) -> None:
    source = (
        "export let shared: int32 = 1\n"
        "export let (width, height) = (10, 20)\n"
        "const hidden: int32 = 2\n"
        "const reexported: int32 = 3\n"
        "export reexported\n\n"
        "fn main(argument: int32) -> None:\n"
        "    print(1)\n"
    )
    assert lint(tmp_path, source) == [("unused-variable", 3)]


def test_unused_imports(tmp_path: Path) -> None:
    (tmp_path / "util.sl").write_text(
        "export fn double(value: int32) -> int32:\n    return value * 2\n\n"
        "export fn triple(value: int32) -> int32:\n    return value * 3\n"
    )
    source = (
        "from util import double, triple\n"
        "import util\n"
        "import util as u\n\n"
        "fn main() -> None:\n"
        "    print(double(1))\n"
        "    print(u.double(2))\n"
    )
    findings = lint(tmp_path, source)
    assert findings == [("unused-import", 1), ("unused-import", 2)]


def test_an_import_used_only_through_a_member_name_is_unused(tmp_path: Path) -> None:
    (tmp_path / "util.sl").write_text("export fn triple(value: int32) -> int32:\n    return value * 3\n")
    source = "from util import triple\nimport util\n\nfn main() -> None:\n    print(util.triple(1))\n"
    assert lint(tmp_path, source) == [("unused-import", 1)]


def test_imports_used_in_types_and_bases_are_used(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        "export record Point:\n    x: int32\n    y: int32\n\nexport class Base:\n    pub v: int32 = 0\n"
    )
    source = (
        "from shapes import Point, Base\n\n"
        "class Child(Base):\n    pub w: int32 = 1\n\n"
        "fn first(points: list[Point]) -> int64:\n    return len(points)\n\n"
        "fn main() -> None:\n    print(first([]))\n"
    )
    assert lint(tmp_path, source) == []


def test_imports_used_as_protocol_parents_and_bounds_are_used(tmp_path: Path) -> None:
    names = "Named", "Aged", "Shown"
    protocols = "".join(f"export protocol {name}:\n    {name.lower()}: int32\n" for name in names)
    (tmp_path / "shapes.sl").write_text(protocols)
    source = (
        "from shapes import Named, Aged, Shown\n\n"
        "export protocol Person(Named):\n    pass\n\n"
        "export fn show[T: Aged & Shown](value: T) -> int32:\n    return value.aged\n"
    )
    assert lint(tmp_path, source) == []


def test_imports_used_only_in_effect_operation_signatures_are_used(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text("export record Pt:\n    x: int32\n\nexport record Box:\n    w: int32\n")
    source = (
        "from shapes import Pt, Box\n\n"
        "effect Draw:\n"
        "    fn draw(p: Pt) -> None:\n"
        "        ...\n"
        "    fn make() -> Box:\n"
        "        ...\n\n"
        "fn main() -> None:\n"
        "    print(1)\n"
    )
    assert lint(tmp_path, source) == []


def test_code_after_return_break_and_continue_is_unreachable(tmp_path: Path) -> None:
    source = (
        "fn f(value: int32) -> int32:\n"
        "    for i in 0..3:\n"
        "        if i == 1:\n"
        "            continue\n"
        "            print(i)\n"
        "        if i == 2:\n"
        "            break\n"
        "            print(i)\n"
        "    return value\n"
        "    print(1)\n"
        "    print(2)\n\n"
        "fn main() -> None:\n"
        "    print(f(1))\n"
    )
    assert lint(tmp_path, source) == [("unreachable-code", 5), ("unreachable-code", 8), ("unreachable-code", 10)]


def test_returning_branches_are_reachable(tmp_path: Path) -> None:
    source = (
        "fn f(value: int32) -> int32:\n"
        "    if value > 1:\n"
        "        return 1\n"
        "    else:\n"
        "        return 2\n\n"
        "fn g(value: int32) -> int32:\n"
        "    try:\n"
        "        return value\n"
        "    finally:\n"
        "        print(0)\n\n"
        "fn main() -> None:\n"
        "    print(f(1) + g(1))\n"
    )
    assert lint(tmp_path, source) == []


def test_shadowed_variables(tmp_path: Path) -> None:
    source = (
        "fn f(value: int32) -> int32:\n"
        "    let total = value\n"
        "    if value > 1:\n"
        "        let total = 2\n"
        "        print(total)\n"
        "    for i in 0..2:\n"
        "        let value = i\n"
        "        print(value)\n"
        "    match (value, 1):\n"
        "        (total, 1) => print(total)\n"
        "        _ => print(0)\n"
        "    return total\n\n"
        "fn main() -> None:\n"
        "    print(f(1))\n"
    )
    assert lint(tmp_path, source) == [
        ("shadowed-variable", 4),
        ("shadowed-variable", 7),
        ("shadowed-variable", 10),
    ]


def test_sibling_scopes_and_globals_are_not_shadowed(tmp_path: Path) -> None:
    source = (
        "let limit: int32 = 3\n\n"
        "fn f(value: int32) -> int32:\n"
        "    let limit = value\n"
        "    for i in 0..2:\n"
        "        print(i)\n"
        "    for i in 0..2:\n"
        "        print(i)\n"
        "    let g = lambda value: int32 -> int32 => value + limit\n"
        "    let _value = 1\n"
        "    return g(1)\n\n"
        "fn main() -> None:\n"
        "    print(f(limit))\n"
    )
    assert lint(tmp_path, source) == []


def test_duplicate_match_arms(tmp_path: Path) -> None:
    source = (
        "fn pick(value: int32) -> int32:\n"
        "    return match value:\n"
        "        1 or 2 => 1\n"
        "        2 => 2\n"
        "        3 if value > 0 => 3\n"
        "        3 => 4\n"
        "        4 or 2 => 5\n"
        "        _ => 0\n\n"
        "fn pair(p: tuple[int32, int32]) -> int32:\n"
        "    return match p:\n"
        "        (1, a) => a\n"
        "        (1, b) => b\n"
        "        (2, c) => c\n"
        "        _ => 0\n\n"
        "fn main() -> None:\n"
        "    print(pick(1) + pair((1, 2)))\n"
    )
    assert lint(tmp_path, source) == [("duplicate-match-arm", 4), ("duplicate-match-arm", 13)]


def test_wildcard_payload_duplicates_a_bound_payload(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/14-match.sl
    source = (
        "fn check(value: Result[int32, string]) -> int32:\n"
        "    return match value:\n"
        "        Ok(_) if 1 > 2 => 0\n"
        "        Ok(number) => number\n"
        "        Ok(_) => 1\n"
        "        Err(_) => 2\n\n"
        "fn main() -> None:\n"
        "    print(check(Ok(1)))\n"
    )
    assert lint(tmp_path, source) == [("duplicate-match-arm", 5)]


def test_duplicate_arm_points_at_the_start_of_its_pattern(tmp_path: Path) -> None:
    path = tmp_path / "main.sl"
    source = (
        "fn pick(value: int32) -> int32:\n"
        "    return match value:\n"
        "        0..=5 => 1\n"
        "        0..=5 if value > 2 => 2\n"
        "        _ => 0\n\n"
        "fn main() -> None:\n"
        "    print(pick(1))\n"
    )
    path.write_text(source)
    [finding] = lint_source(source, "main.sl", path, LintConfig())
    assert (finding.line, finding.column, finding.note) == (4, 9, "the arm on line 3 matches the same values first")  # type: ignore[attr-defined]


def test_a_file_that_does_not_compile_gets_no_lint_findings(tmp_path: Path) -> None:
    path = tmp_path / "main.sl"
    source = "fn main() -> None:\n    let unused = missing\n"
    path.write_text(source)
    problems = lint_source(source, "main.sl", path, LintConfig())
    assert problems and not any(isinstance(problem, LintDiagnostic) for problem in problems)


def test_a_matrix_literal_uses_its_elements_and_not_a_variable_m(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/24-matrices.sl: the `m` of `m![` is not a name.
    source = "fn main() -> None:\n    let m = 1\n    let x = 2.5\n    print(m![x])\n"
    assert lint(tmp_path, source) == [("unused-variable", 2)]


def test_a_function_with_no_effect_is_reported_only_when_the_project_asks(tmp_path: Path) -> None:
    # docs/examples/04-expert/29-pure-functions.sl
    source = (
        "fn square(x: int32) -> int32:\n    return x * x\n"
        "fn shout(x: int32) -> int32:\n    print(x)\n    return x\n"
        "pure fn cube(x: int32) -> int32:\n    return square(x) * x\n"
        "class Cell:\n"
        "    pub n: int32 = 0\n"
        "    pub fn read(self) -> int32:\n        return self.n\n"
        "    pub fn write(self) -> None:\n        self.n += 1\n"
        "fn main() -> None:\n    let cell = Cell()\n    cell.write()\n    print(shout(cube(cell.read())))\n"
    )
    assert lint(tmp_path, source) == []
    findings = lint_source(source, "main.sl", tmp_path / "main.sl", LintConfig({"pure-candidate": "warn"}))
    assert [(str(finding), finding.code, finding.line) for finding in findings] == [  # type: ignore[attr-defined]
        ("'square' has no effects; declare it `pure fn`", "L0201", 1),
        ("'read' has no effects; declare it `pure fn`", "L0201", 10),
    ]


def test_the_contract_of_a_loop_uses_names(tmp_path: Path) -> None:
    # docs/examples/04-expert/30b-loop-contracts.sl
    source = (
        "fn main() -> None:\n    let low = 0\n    let high = 9\n"
        "    for i in 0..3:\n        invariant low <= i\n        print('x')\n"
        "    loop:\n        decreases high\n        break\n"
    )
    assert [str(finding) for finding in lint_source(source, "main.sl", tmp_path / "main.sl", LintConfig())] == []


def test_a_contract_uses_names_and_is_no_pure_candidate(tmp_path: Path) -> None:
    # docs/examples/04-expert/30-contracts.sl
    (tmp_path / "limits.sl").write_text("export const LOW: int32 = 1\nexport const HIGH: int32 = 9\n")
    source = (
        "from limits import LOW, HIGH\n"
        "fn keep(x: int32) -> int32:\n    requires x >= LOW\n    ensures result == x\n    return x\n"
        "fn main() -> None:\n    print(keep(3))\n"
    )
    findings = lint_source(source, "main.sl", tmp_path / "main.sl", LintConfig({"pure-candidate": "warn"}))
    assert [str(finding) for finding in findings] == [  # type: ignore[attr-defined]
        "unused import `HIGH`",
        "'keep' has no effects; declare it `pure fn`",
    ]


def test_a_refinement_type_uses_names(tmp_path: Path) -> None:
    # docs/examples/04-expert/31-refinement-types.sl
    (tmp_path / "limits.sl").write_text(
        "export const LOW: int32 = 1\nexport const HIGH: int32 = 9\nexport type Low = int32 where value > 0\n"
    )
    source = "from limits import LOW, HIGH, Low\ntype Small = Low where value > LOW\n"
    assert [str(finding) for finding in lint_source(source, "main.sl", tmp_path / "main.sl", LintConfig())] == [
        "unused import `HIGH`"
    ]


def test_a_result_type_uses_names(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15h-gadts.sl
    source = "from shapes import Point, Line\nenum Value[T]:\n    At -> Value[Point]\n"
    (tmp_path / "shapes.sl").write_text(
        "export record Point:\n    x: int32\nexport record Line:\n    x: int32\n"
    )
    assert [str(finding) for finding in lint_source(source, "main.sl", tmp_path / "main.sl", LintConfig())] == [
        "unused import `Line`"
    ]


def test_a_bare_variant_is_not_an_unused_name(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15g-enums.sl
    source = (
        "enum Shape:\n"
        "    Circle { radius: int32 }\n"
        "    Empty\n"
        "fn first(shape: Shape) -> int32:\n"
        "    return match shape:\n"
        "        Circle => 1\n"
        "        Empty => 2\n"
        "fn second(shape: Shape) -> int32:\n"
        "    return match shape:\n"
        "        Circle { radius } => 1\n"
        "        Emty => 2\n"
    )
    assert lint(tmp_path, source) == [("unused-variable", 10), ("unused-variable", 11)]


def test_a_clause_reads_the_names_of_its_function(tmp_path: Path) -> None:
    # docs/examples/04-expert/30-contracts.sl
    (tmp_path / "sizes.sl").write_text("".join(f"export const {name}: int32 = 1\n" for name in "abcde"))
    source = (
        "from sizes import a, b, c, d, e as result\n"
        "fn f(a: int32) -> int32:\n"
        "    requires a < b, 'c'\n"
        "    ensures result > 0\n"
        "    return a\n"
        "record R:\n    d: int32\n    invariant d >= 0\n"
        "fn main() -> None:\n    print(f(R { d: 2 }.d))\n"
    )
    unused = ["unused import `a`", "unused import `c`", "unused import `d`", "unused import `result`"]
    findings = lint_source(source, "main.sl", tmp_path / "main.sl", LintConfig())
    assert [str(finding) for finding in findings] == unused


def test_a_value_in_the_text_of_sql_is_reported(tmp_path: Path) -> None:
    """The feature of docs/examples/02-intermediate/30-sqlite.sl."""
    source = (
        "import std.data.sqlite as sqlite\n"
        "class Users:\n"
        "    db: sqlite.Database\n"
        "    fn new(db: sqlite.Database):\n"
        "        self.db = db\n"
        "    pub fn count(self, name: string) -> Result[int64, Error]:\n"
        "        return Ok((try self.db.query(`SELECT '{name}'`)).len())\n"
        "fn main() -> Result[None, Error]:\n"
        "    let db = try sqlite.open(':memory:')\n"
        "    let id = 7\n"
        "    print(try db.query(sql=`SELECT {id}`))\n"
        "    print(try (try db.begin()).query(`SELECT {id}`))\n"
        "    print(try db.query(`SELECT 1`))\n"
        "    print(try db.query('SELECT ?', [`{id}`]))\n"
        "    print(try Users(db).count(`{id}`))\n"
        "    return Ok(None)\n"
    )
    assert lint(tmp_path, source) == [("sql-template", 7), ("sql-template", 11), ("sql-template", 12)]


def test_an_alias_that_nothing_names_is_reported(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/15i-type-aliases.sl
    source = (
        "fn show(early: Early) -> None:\n    print(early is Part)\n\n"
        "type Early = Union[Part, string]\ntype Part = int32\ntype Unused = Part\n"
        "export type Public = int32\ntype _Quiet = int32\n\nfn main() -> None:\n    show(1)\n"
    )
    assert lint(tmp_path, source) == [("unused-alias", 6)]


SERVER = """import std.network.net as net

async fn main() -> Result[None, Error]:
    print('starting')
    let listener = try await net.listen('127.0.0.1', 0)
    print(net.port(listener))
    net.stop(listener)
    return Ok(None)
"""


def test_a_server_that_prints_is_reported_once(tmp_path: Path) -> None:
    assert lint(tmp_path, SERVER) == [("print-in-server", 4)]


@pytest.mark.parametrize(
    "call", ["net.listen('127.0.0.1', 0)", "('127.0.0.1' |> net.listen(0))"], ids=["direct", "piped"]
)
def test_a_piped_server_call_counts_and_a_method_named_print_does_not(tmp_path: Path, call: str) -> None:
    source = SERVER.replace("net.listen('127.0.0.1', 0)", call)
    assert lint(tmp_path, source) == [("print-in-server", 4)]
    box = "class Box:\n    pub a: int32 = 0\n\n    pub fn print(self) -> None:\n        return None\n\n"
    source = source.replace("async fn main", box + "async fn main")
    source = source.replace("print('starting')", "Box().print()").replace("print(net", "let _ = string(net")
    assert lint(tmp_path, source) == []


def test_print_without_a_server_and_a_server_without_print_are_fine(tmp_path: Path) -> None:
    assert lint(tmp_path, "fn main() -> None:\n    print('done')\n") == []
    assert lint(tmp_path, SERVER.replace("print(", "let _ = string(")) == []
