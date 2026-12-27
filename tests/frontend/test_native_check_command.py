"""Compare the standalone Sigil check command with the Python CLI."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from src.cli.command import main
from src.packages.git import tree_checksum
from src.packages.lock import LockEntry, render_lock


DERIVED_BOX = """class Plain:
    pub x: int32 = 1
@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
fn copy[T: Cloneable](value: T) -> T:
    return value.clone()
"""


@pytest.fixture
def native_check_binary(monkeypatch: pytest.MonkeyPatch) -> Path:
    binary = os.environ.get("SIGIL_NATIVE_FRONTEND")
    if not binary:
        pytest.skip("requires a native Sigil compiler executable")
    monkeypatch.delenv("SIGIL_NATIVE_FRONTEND")
    monkeypatch.delenv("SIGIL_NATIVE_CODEGEN", raising=False)
    return Path(binary).absolute()


def run_check(binary: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [binary, "check", *args],
        cwd=cwd,
        env=os.environ | {"PATH": ""},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


@pytest.mark.parametrize(
    ("source", "dependency", "stages"),
    [
        (
            "from helper import size\nfn count() -> int32:\n    return size()\n",
            "import std.numbers.math as math\nexport fn size() -> int32:\n    return 3\n",
            [],
        ),
        ('fn main():\n    print("olá")\n', None, ["lexer", "lexer"]),
        ("fn main():\n    let x = )\n", None, ["parser"]),
        ("fn main():\n    const n = 1\n    n := 2\n    assert 3\n", None, ["analyzer", "analyzer"]),
        ("async fn main():\n    let line = input()\n", None, ["analyzer"]),
        (
            "async fn job() -> int32:\n    return 10\n"
            "async fn main():\n    let task = job()\n    print(1 in (1, task))\n    let _ = await task\n",
            None,
            ["analyzer"],
        ),
        ("import missing.submodule as missing\n", None, ["analyzer"]),
        ("import helper\n", "fn main():\n    pass\n", ["analyzer"]),
        ("fn main():\n    let missing = clone()\n", None, ["analyzer"]),
        ("fn main():\n    let copied = clone(...(1,))\n", None, ["analyzer"]),
        (
            "class Plain:\n    count: int64 = 1\nfn main():\n    let copied = clone([Plain()])\n",
            None,
            ["analyzer"],
        ),
        ("fn copy[T](value: T) -> T:\n    return clone(value)\n", None, ["analyzer"]),
        (
            "fn missing[T](value: T) -> T:\n    return T.empty()\n",
            None,
            ["analyzer"],
        ),
        (
            "protocol Named:\n    fn name(self) -> string\n"
            "fn wrong[T: Named](value: T) -> string:\n    return T.name()\n",
            None,
            ["analyzer"],
        ),
        (
            "protocol Batch:\n    fn merge(self, other: list[Self]) -> int32\n",
            None,
            ["analyzer"],
        ),
        (
            "protocol Batch:\n    fn copy(self) -> list[Self]\n",
            None,
            ["analyzer"],
        ),
        (
            "protocol Transformer:\n    fn apply(self, operation: Callable[Self, Self]) -> Self\n",
            None,
            ["analyzer"],
        ),
        ("protocol Batch:\n    copies: list[Self]\n", None, ["analyzer"]),
        ("protocol Echo[Selfish]:\n    fn echo(self, other: Selfish) -> Selfish\n", None, []),
        ("fn wrong() -> Option[Self]:\n    return None\n", None, ["analyzer"]),
        ("export extern 'C' as 'template' fn convert() -> int32:\n    return 1\n", None, ["analyzer"]),
        ("export extern 'C' fn text(value: string) -> None:\n    return\n", None, ["analyzer"]),
        ("export extern 'C' fn blocked() -> int32:\n    let line = input()\n    return 1\n", None, ["analyzer"]),
        (
            "from helper import first\nexport extern 'C' as 'same' fn second() -> int32:\n    return 2\n",
            "module helper\nexport extern 'C' as 'same' fn first() -> int32:\n    return 1\n",
            ["analyzer"],
        ),
        (
            "let seen: list[int64] = []\n"
            "class Loud:\n    pub fn to_string(self) -> string:\n        seen.append(1)\n        return 'loud'\n"
            "pure fn display(value: Option[list[Loud]]) -> string:\n    return value.to_string()\n",
            None,
            ["analyzer"],
        ),
        (
            "let seen: list[int64] = []\nclass Plain:\n    pub value: int32 = 0\n"
            "class Loud(Plain):\n    pub fn to_string(self) -> string:\n        seen.append(1)\n        return 'loud'\n"
            "pure fn display(value: Plain) -> string:\n    return value.to_string()\n",
            None,
            ["analyzer"],
        ),
        (
            "let seen: list[int64] = []\nclass Plain:\n    pub value: int32 = 0\n"
            "class Loud(Plain):\n    pub fn to_string(self) -> string:\n        seen.append(1)\n        return 'loud'\n"
            "pure fn display(value: list[Plain]) -> string:\n    return string(value)\n",
            None,
            ["analyzer"],
        ),
        (
            "let seen: list[int64] = []\nclass Plain:\n    pub value: int32 = 0\n"
            "class Loud(Plain):\n    pub fn to_string(self) -> string:\n        seen.append(1)\n        return 'loud'\n"
            "pure fn display(value: Plain) -> string:\n    return `{value}`\n",
            None,
            ["analyzer"],
        ),
        ("let seen: list[int64] = []\npure fn f():\n    seen.append(1)\n", None, ["analyzer"]),
        (
            "fn text[T](value: T) -> string:\n    return [value].to_string()\n"
            "fn done() -> None:\n    return\nfn main() -> None:\n    text(1)\n    text(done)\n",
            None,
            ["analyzer"],
        ),
        ("fn main():\n    let value: Equatable = 1\n", None, ["analyzer"]),
        ("class Plain:\n    pub n: int32 = 1\nfn main():\n    let value: Equatable = Plain()\n", None, ["analyzer"]),
        (
            "class EqualOnly:\n    pub fn equals(self, other: Self) -> bool:\n        return true\n"
            "fn main():\n    let value: Hashable = EqualOnly()\n",
            None,
            ["analyzer"],
        ),
        (
            "record Thing:\n    items: list[int32]\nfn main():\n    let value: Hashable = Thing { items: [1] }\n",
            None,
            ["analyzer"],
        ),
        ("fn main():\n    print(hash())\n", None, ["analyzer"]),
        ("fn main():\n    print(hash([1]))\n", None, ["analyzer"]),
        ("fn main():\n    print(hash(...(1,)))\n", None, ["analyzer"]),
        ("fn main():\n    print('a'.equals(1))\n", None, ["analyzer"]),
        ("fn main():\n    print(hash(any(1, 2)))\n", None, ["analyzer"]),
        (
            "fn code[T](value: T) -> int64:\n    return hash(value)\n"
            "class Key:\n    pub fn equals(self, other: Self) -> bool:\n        return true\n"
            "fn main():\n    print(code(Key()))\n",
            None,
            ["analyzer"],
        ),
        (
            "class Key:\n    pub fn equals(self, other: Self) -> bool:\n        return true\n"
            "fn main():\n    let table: map[tuple[Key, int32], int32] = {}\n",
            None,
            ["analyzer"],
        ),
        (
            "class Key:\n    pub fn equals(self, other: Self) -> bool:\n        return true\n"
            "fn code[T: Hashable](value: T) -> int64:\n    return hash(value)\n"
            "fn main():\n    print(code(Key()))\n",
            None,
            ["analyzer"],
        ),
        (DERIVED_BOX + "fn main():\n    print(hash(Box([1])))\n", None, ["analyzer"]),
        ("fn main():\n    print((1).compare())\n", None, ["analyzer"]),
        ("fn main():\n    print((1).compare(...('wrong',)))\n", None, ["analyzer"]),
        (
            "class Key:\n    pub fn compare(self, other: Self) -> int32:\n        let _ = input()\n        return 0\n"
            "fn main():\n    print(max((1, Key()), (1, Key())))\n",
            None,
            ["analyzer"],
        ),
        (DERIVED_BOX + "fn main():\n    let ordered = Box(Box([1])) < Box(Box([2]))\n", None, ["analyzer"]),
        (DERIVED_BOX + "fn main():\n    let copied = copy(Box(Plain()))\n", None, ["analyzer"]),
        (DERIVED_BOX + "fn main():\n    let values = {Box([1])}\n", None, ["analyzer"]),
        (DERIVED_BOX + "fn main():\n    let boxed = Box(lambda x: int32 => x)\n", None, ["analyzer"]),
        (
            "class Named:\n    pub fn to_string(self) -> string:\n        let _ = input()\n        return 'name'\n"
            "fn main():\n    let items = [Named()]\n    print(items)\n",
            None,
            ["analyzer"],
        ),
        ("@derive(Comparable, Comparable)\nclass Value:\n    x: int32 = 1\n", None, ["analyzer"]),
        (
            "@derive(Hashable)\nclass Value:\n    x: int32 = 1\n"
            "    pub fn equals(self, other: Self) -> bool:\n        return true\n",
            None,
            ["analyzer"],
        ),
        (
            "@derive(Cloneable)\nclass Parent:\n    x: int32 = 1\nclass Child(Parent):\n    y: int32 = 2\n",
            None,
            ["analyzer"],
        ),
        (
            "@derive(Default)\nclass A:\n    pub b: B\n@derive(Default)\nclass B:\n    pub a: A\n",
            None,
            ["analyzer", "analyzer"],
        ),
        (
            "@derive(Stringable)\nclass Value:\n    f: Callable[int32, int32] = lambda x: int32 => x\n",
            None,
            ["analyzer"],
        ),
        (
            "@derive(Cloneable)\nclass Point:\n    x: int32 = 1\n"
            "    @finishes\n    pub fn close(self) -> None:\n        print(1)\n"
            "fn main():\n    linear let point = Point()\n    let copy = point.clone()\n    point.close()\n",
            None,
            ["analyzer"],
        ),
    ],
)
def test_standalone_check_matches_reference_json(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    dependency: str | None,
    stages: list[str],
) -> None:
    project = tmp_path / "projeto"
    project.mkdir()
    entry = project / "módulo.sl"
    entry.write_text(source, encoding="utf-8")
    helper = project / "helper.sl"
    if dependency is not None:
        helper.write_text(dependency, encoding="utf-8")

    assert main(["check", "--format=json", str(entry)]) == 0
    reference = capsys.readouterr()
    native = run_check(native_check_binary, tmp_path, str(entry.relative_to(tmp_path)), "--format", "json")

    assert native.returncode == 0
    assert native.stderr == reference.err == ""
    payload = json.loads(native.stdout)
    assert [issue["stage"] for issue in payload["diagnostics"]] == stages
    assert payload == json.loads(reference.out)
    assert set(project.iterdir()) == ({entry} if dependency is None else {entry, helper})
    assert set(tmp_path.iterdir()) == {project}


def test_standalone_check_formats_diagnostics_without_reading_stdin(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text("async fn main():\n    let line = input()\n", encoding="utf-8")
    assert main(["check", str(entry)]) == 1
    reference = capsys.readouterr()

    # Keep stdin open and send no input, as when a user starts the binary at a terminal.
    with subprocess.Popen(
        [native_check_binary, "check", entry.name],
        cwd=tmp_path,
        env=os.environ | {"PATH": ""},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as check:
        try:
            assert check.wait(timeout=10) == 1
        except subprocess.TimeoutExpired:
            check.kill()
            raise
        stdout, stderr = check.communicate()
    assert stdout == reference.out == ""
    assert stderr == reference.err
    assert "help:" in stderr


@pytest.mark.parametrize("args", [(), ("--format",), ("--format=invalid", "main.sl"), ("a.sl", "b.sl")])
def test_standalone_check_rejects_invalid_arguments(
    native_check_binary: Path, tmp_path: Path, args: tuple[str, ...]
) -> None:
    result = run_check(native_check_binary, tmp_path, *args)
    assert result.returncode == 2
    assert result.stdout == ""
    assert "usage: sigil check" in result.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("impure", [False, True])
def test_pure_calls_on_locally_allocated_objects(native_check_binary: Path, tmp_path: Path, impure: bool) -> None:
    entry = tmp_path / "main.sl"
    tail = "    Loud().bump()\n" if impure else ""
    entry.write_text(
        """class Counter:
    pub count: int32 = 0

    pub fn bump(self) -> None:
        self.count += 1

class Loud(Counter):
    pub override fn bump(self) -> None:
        print(99)

fn bump_on(counter: Counter) -> int32:
    counter.bump()
    return counter.count

pure fn make(value: int32) -> int32:
    let observed = bump_on(Counter())
"""
        + tail
        + "    return observed + value\n",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    if impure:
        assert [diagnostic["code"] for diagnostic in diagnostics] == ["E0390"]
        assert "prints" in diagnostics[0]["message"]
    else:
        assert diagnostics == []


def test_local_purity_rejects_objects_that_alias_module_state(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "storage.sl").write_text(
        """module storage
let outside: list[int32] = [1]

export class Leaky:
    pub fn cells(self) -> list[int32]:
        return outside
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """from storage import Leaky

pure fn write(value: int32) -> None:
    let alias = Leaky().cells()
    alias.append(value)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == "E0390"
    assert "reads the module variable 'outside'" in diagnostic["message"]


def test_local_purity_distinguishes_caller_collections_from_fresh_storage(
    native_check_binary: Path, tmp_path: Path
) -> None:
    entry = tmp_path / "main.sl"
    source = """class Counter:
    pub count: int64 = 0
    pub fn add(self, value: int64):
        self.count += value

pure fn tally(rows: list[list[int32]]) -> int64:
    let counter = Counter()
    let lengths: list[int64] = []
    for row in rows:
        lengths.append(row.len())
    for size in lengths:
        counter.add(size)
    return counter.count
"""
    entry.write_text(source, encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []

    entry.write_text(
        source
        + """
pure fn mutate(rows: list[list[int32]]) -> int64:
    let values: list[int32] = []
    values := rows.get(0)
    values.append(1)
    return values.len()
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"]


def test_native_matrix_access_and_shape_members(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let items: Matrix[int8] = m![[1, 2], [3, 4]]
    let at = [0, 1]
    let picked: int8 = items.get(at)
    items.set(value=6, indices=[1, 0])
    let dtype: string = items.dtype()
    let dimension: int64 = items.size() + items.rank()
    let shape: list[int64] = items.shape()
    let reshaped: Matrix[int8] = items.copy().transpose().reshape(shape)
    let expanded: Matrix[int8] = items.permute_axes([1, 0]).squeeze(0).expand_dims(0).flip(0)
    let repeated: Matrix[int8] = items.diagonal().repeat(count=2, axis=0)
    let nonzero: Matrix[int64] = items.nonzero()
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_matrix_scalar_and_axis_reductions_have_distinct_types(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """fn summarize(items: Matrix[int32]) -> float64:
    let total: Matrix[int32] = items.sum(axis=0)
    let index: int64 = items.argmin()
    let spread: float64 = items.var(ddof=1)
    let deviation: Matrix[float64] = items.std(axis=0, ddof=1)
    let quartile: Matrix[float64] = items.quantile(axis=0, part=0.75)
    let accumulated: Matrix[int32] = items.cumsum(0)
    return items.mean()

fn update(items: Matrix[int32]) -> Matrix[int32]:
    let counts = items.copy()
    counts += 1
    counts *= counts
    return counts
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


@pytest.mark.parametrize(
    ("instructions", "code", "message"),
    [
        ("const items = m![1]\n    items.set([0], 2)", "E0366", "Cannot mutate constant Matrix"),
        ("let items = m![1]\n    items.set([0], true)", "E0300", "Cannot use bool as an element of Matrix[float64]"),
        ("let items = m![1]\n    print(items.len())", "E0362", "Unknown matrix member 'len'"),
        ("let items = m![1]\n    print(items.all())", "E0300", "matrix.all needs a mask"),
        ("let items: Matrix[int32] = m![1]\n    print(items.sqrt())", "E0300", "matrix.sqrt needs floats"),
        ("print(m![[1, 2]].matmul(m![[1, 2]]))", "E0398", "The shapes [1, 2] and [1, 2] do not fit together"),
    ],
)
def test_native_reports_invalid_matrix_members(
    native_check_binary: Path, tmp_path: Path, instructions: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(f"fn main():\n    {instructions}\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == code
    assert message in diagnostic["message"]


def test_native_resolves_matrix_standard_library_signatures(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn main():
    let vector = matrix.ones[int32]([3])
    let ordinary: Matrix[float64] = matrix.ones([3])
    let copied: Matrix[int32] = matrix.full_like(vector, 4)
    let raw = matrix.from_rows[int8]([[1, 2], [3, 4]])
    let implicit: Result[Matrix[float64], MatrixError] = matrix.from_rows([![1, 2], ![3, 4]])
    let empty: Result[Matrix[float64], MatrixError] = matrix.from_flat([], [0, 3])
    let sum: Result[Matrix[int32], MatrixError] = matrix.add(vector, copied)
    let quotient: Result[Matrix[float64], MatrixError] = matrix.divide(vector, copied)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


@pytest.mark.parametrize(
    ("expression", "code", "message"),
    [
        ("matrix.from_rows[int8, list[list[int32]]]([[1]])", "E0372", "expects 1 type argument(s), got 2"),
        ("matrix.from_list[int32]([1.5])", "E0307", "cannot convert float32 values to int32"),
        ("matrix.from_list([true])", "E0307", "cannot convert bool values to float64"),
    ],
)
def test_native_matrix_constructors_reject_invalid_sources(
    native_check_binary: Path, tmp_path: Path, expression: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"import std.numbers.matrix as matrix\nfn main():\n    let result = {expression}\n", encoding="utf-8"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == code
    assert message in diagnostic["message"]


def test_native_matrix_conversions_find_the_error_type_without_an_import(
    native_check_binary: Path, tmp_path: Path
) -> None:
    entry = tmp_path / "main.sl"
    source = """fn main():
    let items = m![[1, 2], [3, 4]]
    let converted = items.convert[int8]()
    let flat = items.to_flat_list()
    let rows = items.to_rows()
"""
    entry.write_text(source, encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []

    entry.write_text(source + "\nfn names_error(issue: MatrixError):\n    return\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [hidden_name] = json.loads(checked.stdout)["diagnostics"]
    assert (hidden_name["line"], hidden_name["column"]) == (7, 23)


def test_native_matrix_conversions_take_the_requested_collection_shape(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.numbers.matrix import MatrixError

fn convert(items: Matrix[int32]) -> Result[None, MatrixError]:
    let arrays: array[array[int32, 1], 2] = try items.to_array()
    let nested: list[array[int32, 1]] = try items.to_nested()
    let maybe: Option[list[int32]] = try items.to_nested()
    let direct: Result[list[int32], MatrixError] = items.to_nested()
    return Ok(None)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_matrix_functions_broadcast_a_scalar(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.numbers.matrix as matrix
from std.numbers.matrix import MatrixError

fn compare(items: Matrix[int64]) -> Result[Matrix[int64], MatrixError]:
    let mask: Matrix[bool] = matrix.less(items, 2)
    let choices: Matrix[int64] = matrix.where(mask, 1, 2)
    return matrix.add(choices, 3)
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


@pytest.mark.parametrize(
    ("instruction", "code", "message"),
    [
        ("let converted = m![1].to_nested()", "E0373", "needs an expected type"),
        ("let converted = matrix.isclose(m![1], m![1].convert[int32]())", "E0307", "expects"),
        ("let converted = matrix.isclose(ints, ints)", "E0300", "matrix.isclose needs floats"),
        ("let converted = matrix.add(ints, value)", "E0300", "Cannot use int32 with Matrix[int64]"),
    ],
)
def test_native_reports_invalid_matrix_conversions(
    native_check_binary: Path, tmp_path: Path, instruction: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(
        "import std.numbers.matrix as matrix\n"
        "fn main():\n    let ints: Matrix[int64] = m![1]\n    let value: int32 = 2\n"
        f"    {instruction}\n",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == code
    assert message in diagnostic["message"]


def test_native_project_root_and_package_modules(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    (project / "lib").mkdir()
    (project / "sigil.toml").write_text('[package]\nname = "demo"\nversion = "0.1.0"\n')
    entry = project / "app/start.sl"
    entry.write_text("module demo.app.start\nfrom demo.lib.util import count\nfn main():\n    print(count())\n")
    utility = project / "lib/util.sl"
    utility.write_text("module demo.lib.util\nexport fn count() -> int32:\n    return 7\n")
    names = sorted(project.rglob("*"))

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry.relative_to(tmp_path)))
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == []
    assert sorted(project.rglob("*")) == names

    utility.write_text("module demo.lib.util\nexport fn count() -> int32:\n    let x = )\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert main(["check", "--format=json", str(entry)]) == 0
    assert json.loads(result.stdout) == json.loads(capsys.readouterr().out)


def test_native_manifest_diagnostic_keeps_the_entry_syntax_errors(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / "start.sl"
    entry.write_text("fn main():\n    let x = )\n")
    (tmp_path / "sigil.toml").write_text('[ package ] # answer\n  name = "wrong-name"\n')

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (result.returncode, result.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    assert json.loads(result.stdout) == json.loads(capsys.readouterr().out)


def test_native_project_refuses_an_owned_symlinked_manifest(native_check_binary: Path, tmp_path: Path) -> None:
    entry = tmp_path / "start.sl"
    entry.write_text("fn main():\n    pass\n")
    actual = tmp_path / "actual.toml"
    actual.write_text('[package]\nname = "demo"\n')
    manifest = tmp_path / "sigil.toml"
    manifest.symlink_to(actual)

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (result.returncode, result.stderr) == (0, "")
    [issue] = json.loads(result.stdout)["diagnostics"]
    assert issue["file"] == str(manifest)
    assert issue["message"] == f"refusing to follow symlink '{manifest}'"


def test_native_package_checks_imports_already_loaded_as_local_modules(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / "start.sl"
    entry.write_text("import standalone\nimport demo.helper\n")
    (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n')
    (tmp_path / "standalone.sl").write_text("module standalone\n")
    (tmp_path / "helper.sl").write_text("module demo.helper\nimport standalone\n")

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert main(["check", "--format=json", str(entry)]) == 0
    diagnostics = json.loads(result.stdout)
    assert [item["code"] for item in diagnostics["diagnostics"]] == ["E0341"]
    assert diagnostics == json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("transitive", None),
        ("path_alias", None),
        ("missing", "E0343"),
        ("wrong_name", "E0343"),
        ("symlink_manifest", "E0343"),
        ("local_shadow", "E0339"),
        ("conflict", "E0340"),
        ("indirect_import", "E0341"),
        ("missing_module", "E0387"),
    ],
)
def test_native_path_dependency_graph(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app, wrap, words = (tmp_path / name for name in ("app", "wrap", "words"))
    for folder in (app, wrap, words):
        folder.mkdir()
    top = 'wrap = { path = "../wrap" }\n'
    nested = 'words = { path = "../words" }\n'
    app_source = "import wrap.api\nfn main():\n    print(wrap.api.banner())\n"
    words_name = "words"
    wrap_source = "module wrap.api\nimport words.piece\nexport fn banner() -> string:\n    return words.piece.text()\n"
    if scenario == "path_alias":
        (tmp_path / "words_alias").symlink_to(words, target_is_directory=True)
        top += 'words = { path = "../words_alias" }\n'
    elif scenario == "missing":
        nested = nested.replace("../words", "../absent")
    elif scenario == "wrong_name":
        words_name = "other"
    elif scenario == "local_shadow":
        top += nested
        (app / "words").mkdir()
        app_source = "import words.piece\n" + app_source
    elif scenario == "conflict":
        other = tmp_path / "other"
        other.mkdir()
        (other / "sigil.toml").write_text('[package]\nname = "words"\n')
        top += nested
        nested = nested.replace("../words", "../other")
    elif scenario == "indirect_import":
        app_source = "import words.piece\n" + app_source
    elif scenario == "missing_module":
        wrap_source = wrap_source.replace("words.piece", "words.missing")

    entry = app / "start.sl"
    entry.write_text(app_source)
    (app / "sigil.toml").write_text('[package]\nname = "app"\n\n[dependencies]\n' + top)
    (wrap / "sigil.toml").write_text('[package]\nname = "wrap"\n\n[dependencies]\n' + nested)
    (wrap / "api.sl").write_text(wrap_source)
    manifest = words / "sigil.toml"
    if scenario == "symlink_manifest":
        original = words / "manifest.toml"
        original.write_text(f'[package]\nname = "{words_name}"\n')
        manifest.symlink_to(original)
    else:
        manifest.write_text(f'[package]\nname = "{words_name}"\n')
    (words / "piece.sl").write_text("module words.piece\nexport fn text() -> string:\n    return 'hello'\n")
    before = sorted(tmp_path.rglob("*"))

    native = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (native.returncode, native.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(native.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.fixture
def locked_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    workspace = tmp_path / "workspace"
    member = workspace / "apps/tool"
    member.mkdir(parents=True)
    entry = member / "start.sl"
    entry.write_text("import demo.words\nfn main():\n    print(demo.words.hello())\n")
    (workspace / "sigil.toml").write_text('[workspace]\nmembers = ["apps/tool"]\n')
    (member / "sigil.toml").write_text(
        '[package]\nname = "tool"\n[dependencies]\n'
        'demo = { git = "https://example.invalid/demo", version = ">=1.2, <2" }\n'
    )
    cached = tmp_path / "tree"
    cached.mkdir()
    (cached / "sigil.toml").write_text('[package]\nname = "demo"\nversion = "1.3.0"\n')
    (cached / "words.sl").write_text("module demo.words\nexport fn hello() -> string:\n    return 'hello'\n")
    checksum = tree_checksum(cached)
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    source = cache / "sigil/src" / checksum.removeprefix("sha256v2:")
    source.parent.mkdir(parents=True)
    cached.rename(source)
    lock = workspace / "sigil.lock"
    commit = "a" * 40
    lock.write_text(render_lock([LockEntry("demo", "1.3.0", f"git+https://example.invalid/demo#{commit}", checksum)]))
    (member / "sigil.lock").write_text("version = 2\n")
    return entry, lock, source


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("locked", None),
        ("unlisted", "E0343"),
        ("nearest_unlisted", "E0343"),
        ("unrelated_parent", None),
        ("bad_root_lock", "E0343"),
        ("symlinked_lock", "E0343"),
        ("missing_lock", "E0342"),
        ("missing_cache", "E0342"),
        ("symlinked_cache", "E0342"),
        ("mismatched_version", "E0342"),
        ("invalid_checksum", "E0343"),
        ("legacy_checksum", "E0342"),
        ("missing_commit", "E0343"),
        ("duplicate_package", "E0343"),
    ],
)
def test_native_workspace_lock_selection_and_git_cache(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    locked_workspace: tuple[Path, Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    entry, lock, cached = locked_workspace
    if scenario == "unlisted":
        (lock.parent / "sigil.toml").write_text("[workspace]\nmembers = []\n")
    elif scenario == "nearest_unlisted":
        (entry.parent.parent / "sigil.toml").write_text("[workspace]\nmembers = []\n")
    elif scenario == "unrelated_parent":
        (entry.parent.parent / "sigil.toml").write_text("[package\n")
    elif scenario == "bad_root_lock":
        lock.write_text("version = 4\n")
    elif scenario == "symlinked_lock":
        actual = lock.with_suffix(".toml")
        lock.rename(actual)
        lock.symlink_to(actual)
    elif scenario == "missing_lock":
        lock.unlink()
    elif scenario in {"missing_cache", "symlinked_cache"}:
        moved = cached.with_name("moved")
        cached.rename(moved)
        if scenario == "symlinked_cache":
            cached.symlink_to(moved, target_is_directory=True)
    elif scenario == "mismatched_version":
        lock.write_text(lock.read_text().replace('version = "1.3.0"', 'version = "2.0.0"'))
    elif scenario == "invalid_checksum":
        lock.write_text(lock.read_text().replace(cached.name, "../outside"))
    elif scenario == "legacy_checksum":
        lock.write_text(lock.read_text().replace("sha256v2:", "sha256:"))
    elif scenario == "missing_commit":
        lock.write_text(lock.read_text().replace("#" + "a" * 40, ""))
    elif scenario == "duplicate_package":
        text = lock.read_text()
        lock.write_text(text + text[text.index("[[package]]") :])
    before = sorted(tmp_path.rglob("*"))

    native = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (native.returncode, native.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(native.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("default", None),
        ("named", None),
        ("inherited_mismatch", "E0342"),
        ("explicit_transitive", None),
        ("local_transitive", "E0343"),
        ("missing_default", "E0342"),
        ("invalid_default", "E0345"),
        ("unknown_named", "E0343"),
    ],
)
def test_native_registry_cache_uses_the_selected_index(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cache = tmp_path / "cache"
    config = tmp_path / "config" / "sigil"
    config.mkdir(parents=True)
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config.parent))

    private = "https://example.invalid/private"
    public = "https://example.invalid/public"
    selected = private
    requested = 'wrap = { version = "^1", registry = "inside" }\n'
    declared = f'[registries]\ninside = "{private}"\n'
    default = public
    nested = 'piece = "1"\n'
    nested_registries = ""
    piece_index = private
    if scenario in {"default", "missing_default", "invalid_default"}:
        requested, declared = 'wrap = "^1"\n', ""
        default = private if scenario == "default" else ""
        if scenario == "invalid_default":
            default = "http://example.invalid/index"
    if scenario == "inherited_mismatch":
        piece_index = public
    if scenario in {"explicit_transitive", "local_transitive"}:
        piece_index = public if scenario == "explicit_transitive" else "file:///srv/registry"
        nested_registries = f'[registries]\nexplicit = "{piece_index}"\n'
        nested = 'piece = { version = "1", registry = "explicit" }\n'
    if scenario == "unknown_named":
        declared = ""
    if default:
        (config / "config.toml").write_text(f'[registry]\nindex = "{default}"\n')

    entries = []
    for name, index, manifest, module, body in (
        (
            "wrap",
            selected,
            f'[package]\nname = "wrap"\n{nested_registries}\n[dependencies]\n{nested}',
            "ops.sl",
            "module wrap.ops\nfrom piece.text import hello\nexport fn wrap() -> string:\n    return hello()\n",
        ),
        (
            "piece",
            piece_index,
            '[package]\nname = "piece"\n',
            "text.sl",
            "module piece.text\nexport fn hello() -> string:\n    return 'registry'\n",
        ),
    ):
        tree = tmp_path / name
        tree.mkdir()
        (tree / "sigil.toml").write_text(manifest)
        (tree / module).write_text(body)
        checksum = tree_checksum(tree)
        target = cache / "sigil/src" / checksum.removeprefix("sha256v2:")
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.rename(target)
        entries.append(
            LockEntry(
                name,
                "1.1.0",
                f"registry+{index}#{'a' * 40}",
                checksum,
                f"https://example.invalid/{name}#{'b' * 40}",
            )
        )

    app = tmp_path / "app"
    app.mkdir()
    (app / "sigil.toml").write_text(f'[package]\nname = "app"\n{declared}\n[dependencies]\n{requested}')
    (app / "sigil.lock").write_text(render_lock(entries))
    entry = app / "start.sl"
    entry.write_text("from wrap.ops import wrap\nfn main():\n    print(wrap())\n")

    result = run_check(native_check_binary, tmp_path, "--format=json", str(entry))
    assert (result.returncode, result.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(result.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("locked", None),
        ("invalid_lock", "E0343"),
        ("missing_lock", "E0342"),
        ("missing_path", "E0343"),
        ("duplicate_block", "E0343"),
        ("unterminated_block", "E0343"),
        ("project_block", "E0343"),
    ],
)
def test_native_script_manifest_and_own_lock(
    scenario: str,
    code: str | None,
    native_check_binary: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cache = tmp_path / "cache"
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "sigil.toml").write_text('[package]\nname = "demo"\nversion = "1.0.0"\n')
    (tree / "text.sl").write_text("module demo.text\nexport fn hello() -> string:\n    return 'script'\n")
    checksum = tree_checksum(tree)
    target = cache / "sigil/src" / checksum.removeprefix("sha256v2:")
    target.parent.mkdir(parents=True)
    tree.rename(target)

    entry = tmp_path / "tool.sl"
    git = "https://example.invalid/demo"
    block = f'# /// sigil\n# [dependencies]\n# demo = {{ git = "{git}", version = "^1" }}\n# ///\n'
    if scenario == "duplicate_block":
        block += block
    elif scenario == "unterminated_block":
        block = block.removesuffix("# ///\n")
    elif scenario == "missing_path":
        block = '# /// sigil\n# [dependencies]\n# demo = { path = "absent" }\n# ///\n'
    elif scenario == "project_block":
        (tmp_path / "sigil.toml").write_text('[package]\nname = "app"\n')
    entry.write_text(
        "#!/usr/bin/env sigil\n# A script with a lockfile.\n\n" + block + "import demo.text\nprint(demo.text.hello())\n"
    )

    lock = tmp_path / "tool.sl.lock"
    if scenario == "invalid_lock":
        lock.write_text("version = 2\n")
    elif scenario != "missing_lock":
        lock.write_text(render_lock([LockEntry("demo", "1.0.0", f"git+{git}#{'a' * 40}", checksum)]))
    (tmp_path / "sigil.lock").write_text("version = 2\n")
    before = sorted(tmp_path.rglob("*"))

    result = run_check(native_check_binary, tmp_path, "--format=json", entry.name)
    assert (result.returncode, result.stderr) == (0, "")
    assert main(["check", "--format=json", str(entry)]) == 0
    payload = json.loads(result.stdout)
    assert [item["code"] for item in payload["diagnostics"]] == ([] if code is None else [code])
    assert payload == json.loads(capsys.readouterr().out)
    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.parametrize(
    ("expression", "code", "message"),
    [
        ("tiny += (true ? 1 : 128)", "E0380", "Value 128 out of range for int8"),
        ("let value = tiny + match true:\n        _ => -129", "E0380", "Value -129 out of range for int8"),
        ("let value = wide + (true ? 1.0 : float32(2))", "E0300", "between float64 and float32"),
    ],
)
def test_numeric_choice_keeps_operand_range_and_explicit_cast(
    native_check_binary: Path, tmp_path: Path, expression: str, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(
        f"fn main() -> None:\n    let tiny: int8 = 7\n    let wide: float64 = 3.0\n    {expression}\n"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert any(item["code"] == code and message in item["message"] for item in diagnostics), diagnostics


@pytest.mark.parametrize(
    ("clause", "call"),
    [
        ("0 < x <= limit", "bounded(6)"),
        ("x >= 1 and enabled", "bounded(enabled=false, x=2)"),
        ("not enabled or x % 2 == 0", "bounded(3)"),
        ("x > 0", "bounded(-1)"),
    ],
)
def test_static_preconditions_on_scalar_calls(
    native_check_binary: Path, tmp_path: Path, clause: str, call: str
) -> None:
    (tmp_path / "main.sl").write_text(
        "fn bounded(x: int32, limit: int32 = 5, enabled: bool = true) -> int32:\n"
        f"    requires {clause}\n"
        "    return x\n"
        f"let result = {call}\n"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["message"]) for item in diagnostics] == [
        (4, "E0401", f"This call breaks the contract of 'bounded': requires {clause}")
    ]


def test_static_precondition_keeps_the_clause_message(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        r"""fn selected(value: int32) -> int32:
    requires value > 0, 'positive\nplease'
    return value
fn main():
    print(selected(-1))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["note"]) == (
        "E0401",
        "This call breaks the contract of 'selected': requires value > 0",
        r"positive\nplease",
    )


def test_static_precondition_preserves_short_circuit_calls(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn guarded(x: int32, enabled: bool) -> int32:
    requires not enabled or x > 0
    return x

fn use_unknown(enabled: bool):
    print(guarded(-1, enabled))

fn main():
    print(guarded(-1, false))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_requires_checks_pure_reads_and_calls(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Account:
    amounts: list[int32]
    balance: int64

fn has_funds(account: Account, amount: int64) -> bool:
    return account.amounts.len() > 0 and amount <= account.balance

fn withdraw(account: Account, amount: int64) -> int64:
    requires has_funds(account, amount)
    return account.balance - amount

fn main():
    print(withdraw(Account { amounts: [1, 2], balance: 10 }, 4))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_requires_reports_an_impure_call(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn logs() -> bool:
    print('work')
    return true
fn work():
    requires logs()
    return
fn main():
    work()
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0390", 5, 14)
    assert diagnostic["message"] == "The `requires` clause of 'work' must be pure but calls 'logs', which prints"
    assert diagnostic["note"] == "'logs' prints at line 2"
    assert diagnostic["help"] == "A contract only reads values, so do this work outside of it"


def test_static_precondition_uses_the_imported_contract_source(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "bounds.sl").write_text(
        """module bounds

export fn checked(x: int32) -> int32:
    requires x >= 0
    return x
"""
    )
    (tmp_path / "main.sl").write_text(
        """from bounds import checked
fn main():
    print(checked(-2))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["file"], item["line"], item["code"], item["message"]) for item in diagnostics] == [
        ("main.sl", 3, "E0401", "This call breaks the contract of 'checked': requires x >= 0")
    ]


@pytest.mark.parametrize(
    ("statement", "kind", "value"),
    [
        ("let y = 1e300", "float32", "1e300"),
        ("let y: float32 = 3.4028236e38", "float32", "3.4028236e38"),
        ("let y: float64 = 1.7976931348623159e308", "float64", "1.7976931348623159e308"),
        ("print(x * 1e300)", "float32", "1e300"),
    ],
)
def test_final_float_literal_width_controls_range_error(
    native_check_binary: Path, tmp_path: Path, statement: str, kind: str, value: str
) -> None:
    (tmp_path / "main.sl").write_text(f"fn main():\n    let x: float32 = 1.0\n    {statement}\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["code"], item["message"]) for item in diagnostics] == [
        ("E0380", f"Value {value} out of range for {kind}")
    ]


def test_float_literals_use_their_context_before_range_validation(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let small: float32 = 3.4028235e38
    let wide: float64 = 1.7976931348623157e308
    let maybe: Option[float64] = 1e300
    let either: Union[float64, string] = 1e300
    print(wide * (true ? 1.0 : 1e80))
    print(1e300 * wide)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_complex_literal_components_fit_float64(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main():\n    let finite = 1e300i\n    let infinite = 1e400i\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["message"]) for item in diagnostics] == [
        (3, "E0300", "Complex literal component is out of range for float64")
    ]


def test_pipeline_error_is_not_a_user_constructible_record(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main():\n    let error = PipelineError { code: 'io', message: 'missing' }\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["help"]) == (
        "E0300",
        "A program cannot build a PipelineError",
        "Declare a record with a `message`, and return it as an Error",
    )


def test_map_iterators_expose_key_and_value_as_entry(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn get_key[K, V](entry: Entry[K, V]) -> K:
    return entry.key

fn values() -> Iterator[Entry[string, int64]]:
    yield from {'a': int64(42)}

fn main() -> Result[None, PipelineError]:
    let table: map[string, int64] = {'a': 42}
    for entry in iter(table):
        let (key, value) = entry
        let pair: tuple[string, int64] = entry
        let copied: Entry[string, int64] = pair
        let text: string = copied.key.upper()
        let number: int64 = copied.value
        print(get_key(entry))
    for entry in values():
        print(entry.value)
    return Ok(None)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_entry_fields_are_read_only(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn inspect(entry: Entry[string, int32]):
    entry.key := 'other'
    print(entry.missing)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["message"]) for item in diagnostics] == [
        (2, "E0365", "Invalid assignment target"),
        (3, "E0362", "Unknown Entry member 'missing'"),
    ]


def test_constructor_dispatch_does_not_expose_uninitialized_subclass_fields(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "bases.sl").write_text(
        """module bases
export class Base:
    fn new():
        let _ = self.read()
    pub fn read(self) -> int32:
        return 0
"""
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from bases import Base
class Child(Base):
    value: int32
    fn new(value: int32):
        super()
        self.value = value
    pub override fn read(self) -> int32:
        return self.value
fn main():
    let child = Child(42)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["stage"], diagnostic["file"], diagnostic["line"]) == ("analyzer", "main.sl", 3)


@pytest.mark.parametrize(
    ("condition", "column", "code", "message"),
    [
        ("0 < narrow < 128", 24, "E0380", "Value 128 out of range for int8"),
        ("narrow < 1 < wide", 22, "E0300", "Cannot compare int8 with int64"),
    ],
)
def test_numeric_chain_literals_keep_one_type(
    native_check_binary: Path, tmp_path: Path, condition: str, column: int, code: str, message: str
) -> None:
    (tmp_path / "main.sl").write_text(
        "fn main():\n    let narrow: int8 = 1\n    let wide: int64 = 3\n" + f"    print({condition})\n"
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["line"], diagnostic["column"], diagnostic["code"], diagnostic["message"]) == (
        4,
        column,
        code,
        message,
    )


def test_spreading_a_map_requires_explicit_entries_or_keys(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text("fn main():\n    let values = {'a': 1}\n    print([...values])\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["help"]) == (
        "E0300",
        "List spread requires a list source",
        "Spread `iter(values)` for its entries, or `values.keys()`",
    )


def test_complex_constructor_contextualizes_components(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn main():
    let real = complex(real=3)
    let imag = complex(imag=4)
    let positional = complex(3)
    let both = complex(imag=1e300 * 10.0, real=1e300)
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []

    source.write_text("fn main():\n    let invalid = complex(2i)\n")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"]) == ("E0300", "Cannot use complex as a complex component")


@pytest.mark.parametrize(
    ("declaration", "probe", "code"),
    [
        (
            "class Lookup:\n    pub fn contains(self, value: int32) -> bool:\n"
            "        let _ = input()\n        return false\n",
            "fn main():\n    print(1 in Lookup())\n",
            "E0300",
        ),
        (
            "let calls: int32 = 0\nclass Lookup[T]:\n    pub fn contains(self, value: T) -> bool:\n"
            "        calls += 1\n        return true\n",
            "pure fn probe() -> bool:\n    return 1 in Lookup[int32]()\n",
            "E0390",
        ),
    ],
)
def test_class_membership_checks_effects(
    native_check_binary: Path, tmp_path: Path, declaration: str, probe: str, code: str
) -> None:
    (tmp_path / "main.sl").write_text(declaration + probe)
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == code
    assert "contains" in (diagnostic["message"] + (diagnostic["note"] or ""))


def test_native_inherited_precondition_rejects_a_literal_call(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Wallet:
    pub fn debit(self, amount: int64) -> int64:
        requires 0 < amount, 'debit must be positive'
        return amount

class Pocket(Wallet):
    pub override fn debit(self, amount: int64) -> int64:
        return amount - 1

fn main():
    print(Pocket().debit(0))
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"], diagnostic["note"]) == (
        "E0401",
        "This call breaks the contract of 'debit': requires 0 < amount",
        "debit must be positive",
    )


def test_native_override_cannot_add_a_precondition(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Wallet:
    pub fn debit(self, amount: int64) -> int64:
        return amount

class Pocket(Wallet):
    pub override fn debit(self, amount: int64) -> int64:
        requires amount > 0
        return amount - 1
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["message"]) == (
        "E0400",
        7,
        "An override cannot add a `requires`: code that calls 'debit' through a base does not know it",
    )


def test_native_combining_bases_checks_precondition_compatibility(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class First:
    pub fn debit(self, amount: int64) -> int64:
        requires amount > 0
        return amount

class Second:
    pub fn debit(self, amount: int64) -> int64:
        return amount

class Both(First, Second):
    pub override fn debit(self, amount: int64) -> int64:
        return amount
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["message"]) == (
        "E0400",
        "The bases 'First' and 'Second' of 'Both' require different things for 'debit'",
    )


def test_native_pure_methods_can_read_borrowed_fields(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Shelf:
    items: list[string]

    fn new(items: list[string]):
        self.items = items

    pub pure fn first(self) -> string:
        return self.items.get(0)

    pub pure fn label(self) -> string:
        return `Book: {self.first()}`

fn main():
    print(Shelf(['Patterns']).label())
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_pure_methods_reject_changing_a_borrowed_receiver(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32 = 0

    pub pure fn increase(self):
        self.value += 1

fn main():
    Counter().increase()
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (
        diagnostic["code"],
        diagnostic["line"],
        diagnostic["column"],
        diagnostic["message"],
        diagnostic["note"],
    ) == (
        "E0391",
        5,
        20,
        "'increase' is declared pure but changes `self`",
        "The function assigns the field 'value'",
    )


@pytest.mark.parametrize(
    ("import_line", "expression"),
    [
        ("import std.formats.regex as regex", "regex.compile(pattern=r'a(b')"),
        ("from std.formats.regex import compile as prepare", "prepare('a(b')"),
    ],
)
def test_native_reports_invalid_literal_regex_at_compile_time(
    native_check_binary: Path, tmp_path: Path, import_line: str, expression: str
) -> None:
    (tmp_path / "main.sl").write_text(f"{import_line}\nlet found = {expression}\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    [diagnostic] = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["message"]) == (
        "E0399",
        2,
        "Wrong pattern at position 1: expected a ')' for this '('",
    )


def test_native_regex_still_checks_dynamic_patterns_when_called(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.regex as regex
fn main():
    let dynamic = 'a(b'
    let first = regex.compile(dynamic)
    let second = regex.parse('a(b')
"""
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


@pytest.mark.parametrize(
    ("other_use", "accepted"),
    [
        ("", True),
        ("fn change():\n    let alias = WORDS\n    alias.append('late')\n", False),
        ("export WORDS\n", False),
    ],
)
def test_native_purity_proves_private_literal_lists_only_when_they_do_not_escape(
    native_check_binary: Path, tmp_path: Path, other_use: str, accepted: bool
) -> None:
    (tmp_path / "main.sl").write_text(
        "const WORDS = ['one', 'two']\n"
        "pure fn accepts(word: string) -> bool:\n"
        "    return WORDS.contains(word) and WORDS.len() == 2\n" + other_use,
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert (not diagnostics) is accepted, diagnostics


def test_native_pure_functions_can_match_a_fieldless_enum(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Unit:
    Hour
    Minute
    Second

pure fn seconds(unit: Unit) -> int64:
    return match unit:
        Unit.Hour => 3600
        Unit.Minute => 60
        _ => 1
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []


def test_native_signed_integer_operands_use_the_type_of_the_left_literal(
    native_check_binary: Path, tmp_path: Path
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("const VALUE: int64 = -9223372036854775807 - 1\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    assert json.loads(checked.stdout)["diagnostics"] == []

    source.write_text("const VALUE: int64 = 1 + -9223372036854775807\n", encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    errors = json.loads(checked.stdout)["diagnostics"]
    assert [(error["code"], error["message"]) for error in errors] == [
        ("E0380", "Value -9223372036854775807 out of range for int32")
    ]


@pytest.mark.parametrize(
    ("storage", "allowed"),
    [
        ("let values: list[int32] = []", True),
        ("let values = input", False),
    ],
)
def test_native_purity_tracks_fresh_lists_across_helper_calls(
    native_check_binary: Path, tmp_path: Path, storage: str, allowed: bool
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        "fn add_one(output: list[int32]):\n"
        "    output.append(1)\n"
        "pure fn tally(input: list[int32]) -> int64:\n"
        f"    {storage}\n"
        "    add_one(output=values)\n"
        "    return values.len() + input.len()\n",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (checked.returncode, checked.stderr) == (0, "")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert (not diagnostics) is allowed, diagnostics
