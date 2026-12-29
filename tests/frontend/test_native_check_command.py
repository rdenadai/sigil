"""Compare the standalone Sigil check command with the Python CLI."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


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

LINEAR_MATCH = """class Transaction:
    @finishes
    pub fn commit(self) -> string:
        return 'done'

fn finish(choice: Result[None, string]) -> string:
    linear let transaction = Transaction()
    return match choice:
        Ok(_) => transaction.commit()
        Err(_) => """


LINEAR_LIST = """@finishes(names)
fn announce(names: list[string]) -> None:
    print(names.len())

fn main() -> None:
    let counts = {'ana': 1}
    linear let names = ['ana']
    names.append('bia')
    announce(names)
"""


CONTRACT_ON_VIRTUAL_READ = """class Counter:
    values: list[int32] = [1]

    pub fn size(self) -> int64:
        return len(self.values)

    pub fn check_size(self) -> int64:
        ensures result == self.size()
        return 1
"""

IMPURE_OVERRIDE = """
class Loud(Counter):
    pub override fn size(self) -> int64:
        print('called')
        return 1
"""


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
        (
            "literal ticks: float64 = $value * 2\nconst duration = comptime 4ticks\n",
            None,
            [],
        ),
        (
            "literal ticks: int32 = $value * 2\npure fn time() -> int32:\n    return 4ticks\n",
            None,
            [],
        ),
        ("let sensor = 4ticks\n", None, ["analyzer"]),
        ("literal ticks: int32 = 1\n", None, ["analyzer"]),
        ("literal ticks: int32 = $value\nliteral ticks: int32 = $value\n", None, ["analyzer"]),
        ("literal i: complex = $value\n", None, ["analyzer"]),
        (
            "fn read() -> string:\n    return input()\n"
            "fn read_any(reader: Callable[string] & {Blocking}) -> string:\n    return reader()\n"
            "fn output():\n    let source: Callable[string] & {Blocking} = read\n    print(read_any(source))\n",
            None,
            [],
        ),
        (
            "async fn read_async(reader: Callable[string] & {Blocking}) -> string:\n    return reader()\n",
            None,
            ["analyzer"],
        ),
        (
            "type Score = int32 where 0 <= value <= 100\n"
            "pure fn bounded(number: int32) -> Score:\n"
            "    ensures result == number\n    return Score(number)\n",
            None,
            [],
        ),
        (
            "enum Speed:\n    Stopped\n    Moving { distance: int32, time: int32 }\n"
            "pure fn average(speed: Speed) -> Option[int32]:\n"
            "    ensures result is not None or speed == Speed.Stopped or match speed:\n"
            "        Moving { time } => time <= 0\n        _ => false\n"
            "    return match speed:\n        Moving { distance, time } if time > 0 => distance // time\n"
            "        _ => None\n",
            None,
            [],
        ),
        (
            "pure fn swap(values: array[int32, 2]) -> array[int32, 2]:\n"
            "    let items = ![0, 0]\n    let alias = items\n"
            "    alias.set(0, values.get(1))\n    alias.set(1, values.get(0))\n    return items\n",
            None,
            [],
        ),
        (
            "lemma fn proof(n: int32) -> None:\n    ensures n == n\n    return\n"
            "fn main() -> None:\n    let item = proof(1)\n",
            None,
            ["analyzer"],
        ),
        (
            "lemma fn proof(n: int32) -> None:\n    ensures n == n\n    return\n"
            "fn main() -> None:\n    let item = 1\n    proof(item := 2)\n",
            None,
            ["analyzer"],
        ),
        (
            "lemma fn proof(n: int32) -> None:\n    ensures n == n\n    print(n)\n",
            None,
            ["analyzer"],
        ),
        (
            "lemma fn proof(n: int32) -> None:\n    ensures n == n\n    return\n"
            "fn noisy() -> int32:\n    print(1)\n    return 1\n"
            "fn main() -> None:\n    proof(noisy())\n",
            None,
            ["analyzer"],
        ),
        (LINEAR_LIST, None, []),
        (CONTRACT_ON_VIRTUAL_READ, None, []),
        (CONTRACT_ON_VIRTUAL_READ + IMPURE_OVERRIDE, None, ["analyzer"]),
        (LINEAR_LIST + "    names.append('caio')\n", None, ["analyzer"]),
        (LINEAR_MATCH + "transaction.commit()\n", None, []),
        (LINEAR_MATCH + "'unfinished'\n", None, ["analyzer"]),
        (
            "import std.files.fs as fs\n"
            "fn main() -> None:\n"
            "    let info = fs.FileInfo { kind: 'file', size: 10, modified_ms: 0, mode: 0 }\n"
            "    print(info.kind)\n",
            None,
            ["analyzer"],
        ),
        (
            "import helper\nfn main() -> None:\n    helper.VALUE := 7\n",
            "export const VALUE: int32 = 1\n",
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


def test_native_purity_tracks_destructured_writes(native_check_binary: Path, tmp_path: Path) -> None:
    entry = tmp_path / "main.sl"
    source = """pure fn swap(a: int8, b: int8) -> int8:
    let left = a
    let right = b
    (left, right) := (right, left)
    return match (left, right):
        (3 or 4, _) => 7
        (n, _) => n
"""
    entry.write_text(source, encoding="utf-8")
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert json.loads(checked.stdout)["diagnostics"] == []

    entry.write_text(
        """let value: int32 = 1
pure fn change(x: int32) -> int32:
    let other = 2
    (value, other) := (x, 2)
    return other
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert [item["code"] for item in json.loads(checked.stdout)["diagnostics"]] == ["E0390"]

    entry.write_text(
        """pure fn mutate(rows: list[list[int32]]) -> int64:
    let values: list[int32] = []
    let another: int32 = 0
    (values, another) := (rows.get(0), 1)
    values.append(another)
    return values.len()
""",
        encoding="utf-8",
    )
    checked = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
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


def test_legacy_check_matches_sigilc_editor_diagnostics(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from src.main import main as legacy_main

    entry = tmp_path / "main.sl"
    entry.write_text("fn main() -> int32:\n    return false\n", encoding="utf-8")
    arguments = ["--check", str(entry), "--format", "json"]
    assert legacy_main(arguments) == 0
    reference = capsys.readouterr()
    native = subprocess.run(
        [native_check_binary, "legacy", *arguments], cwd=tmp_path, capture_output=True, text=True, timeout=20
    )
    assert (native.returncode, native.stderr) == (0, reference.err)
    assert json.loads(native.stdout) == json.loads(reference.out)
    assert list(tmp_path.iterdir()) == [entry]


def test_imported_generic_method_cannot_expand_itself(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "box.sl").write_text(
        "export class Box:\n    pub fn grow[T](self, value: T) -> int32:\n        return self.grow[list[T]]([value])\n"
    )
    (tmp_path / "main.sl").write_text("from box import Box\nfn main() -> None:\n    print(Box().grow[int32](1))\n")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(result.stdout)["diagnostics"]
    assert (error["code"], error["file"], error["line"], error["column"]) == ("E0379", "box.sl", 3, 21)


@pytest.mark.parametrize("write", [True, False])
def test_later_assignment_invalidates_imported_defaults(native_check_binary: Path, tmp_path: Path, write: bool) -> None:
    (tmp_path / "state.sl").write_text(
        "export fn left(value: int32 = 1) -> int32:\n    return value\n"
        "export fn right(value: int32 = 2) -> int32:\n    return value\n"
        "export let f: Callable[int32, int32] = left\n"
    )
    (tmp_path / "reader.sl").write_text("import state\nexport fn read() -> int32:\n    return state.f()\n")
    assignment = "    state.f := state.right\n" if write else ""
    (tmp_path / "main.sl").write_text(
        f"import state\nimport reader\nfn main() -> None:\n{assignment}    print(reader.read())\n"
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if write:
        [error] = errors
        assert (error["code"], error["file"], error["line"], error["column"]) == ("E0381", "reader.sl", 3, 18)
    else:
        assert errors == []


@pytest.mark.parametrize("nested", ["Box[T]", "T", "Box[int32]"])
def test_type_growth_across_a_static_method(native_check_binary: Path, tmp_path: Path, nested: str) -> None:
    (tmp_path / "main.sl").write_text(
        "class Box[T]:\n"
        "    pub static fn go(n: int32) -> int32:\n"
        "        if n == 0:\n"
        "            return 0\n"
        "        return helper[T](n)\n\n"
        "fn helper[T](n: int32) -> int32:\n"
        f"    return Box[{nested}].go(n - 1)\n\n"
        "fn main() -> None:\n"
        "    print(Box[int32].go(3))\n"
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    errors = json.loads(result.stdout)["diagnostics"]
    if nested == "Box[T]":
        [error] = errors
        assert (error["code"], error["line"], error["column"]) == ("E0379", 8, 24)
    else:
        assert errors == []
