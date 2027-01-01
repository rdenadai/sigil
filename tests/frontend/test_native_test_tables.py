"""`@parametrize`, `@given` and `@case` on tests (SEP-122)."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from tests.frontend.native_linker import invoke

CART = """from std.language.testing import Draw

fn total(cart: list[int32]) -> int64:
    let amount: int64 = 0
    for item in cart:
        amount += int64(item)
    return amount

fn cart() -> list[int32]:
    let items: list[int32] = []
    return items

fn price() -> int32 & {Draw}:
    return perform Draw.int32(0, 10000)

fn cart_cases() -> map[string, tuple[int32, int32, int64]]:
    return {
        'two prices': (120, 80, 200),
        'free item': (0, 80, 80),
        'refund': (120, -20, 100),
    }

@inject(cart)
@parametrize(cart_cases())
test 'cart total'(cart: list[int32], a: int32, b: int32, expected: int64):
    cart.append(a)
    cart.append(b)
    assert total(cart) == expected

@inject(cart)
@given(amount=price())
@case({'free': 0, 'upper bound': 10000})
test 'adding an item'(cart: list[int32], amount: int32):
    let before = total(cart)
    cart.append(amount)
    assert total(cart) == before + int64(amount)
"""

DIVISION = """@parametrize(divisor={'two': 2, 'ten': 10})
@given
@case([-1, 0, 1])
test 'floor division reconstructs the input'(divisor: int32, n: int32):
    let q = n // divisor
    let r = n % divisor
    assert int64(q) * int64(divisor) + int64(r) == int64(n)
"""


def run(
    toolchain: tuple[Path, dict[str, str]], tmp_path: Path, program: str, *arguments: str
) -> subprocess.CompletedProcess[str]:
    source = tmp_path / "table_test.sl"
    source.write_text(program, encoding="utf-8")
    return invoke(toolchain, source, "test", *arguments, str(source))


def results(result: subprocess.CompletedProcess[str]) -> dict[str, dict]:
    return {item["name"]: item for item in json.loads(result.stdout)["results"]}


@pytest.mark.e2e
def test_rows_and_explicit_cases_give_one_result_each(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    result = run(standalone_linker, tmp_path, CART, "--seed=42", "--jobs=4")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "running 4 tests from" in result.stdout
    # The rows of a map go in the order of their keys.
    assert (
        "test cart total[free item] ... ok\ntest cart total[refund] ... ok\ntest cart total[two prices] ... ok\n"
        "test adding an item ... ok (100 cases)\n"
    ) in result.stdout


@pytest.mark.e2e
def test_a_failed_row_names_its_inputs_and_can_be_filtered(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    program = CART.replace("(120, -20, 100)", "(120, -20, 99)")
    result = run(standalone_linker, tmp_path, program, "--filter=refund")
    assert result.returncode == 1, result.stderr
    assert "running 1 test from" in result.stdout
    assert "test cart total[refund] ... FAILED" in result.stdout
    assert "  left:  100\n  right: 99\n" in result.stdout
    assert "inputs: a, b, expected = (120, -20, 99)" in result.stdout
    assert "0 passed, 1 failed" in result.stdout


@pytest.mark.e2e
def test_a_failed_explicit_case_names_its_source(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    program = """@given
@case([1, 2])
@case({'negative': -3})
test 'positive'(n: int32 from small()):
    assert n > 0

from std.language.testing import Draw

fn small() -> int32 & {Draw}:
    return perform Draw.int32(1, 3)
"""
    result = run(standalone_linker, tmp_path, program, "--format=json")
    assert result.returncode == 1, result.stderr
    message = results(result)["positive"]["message"]
    assert "explicit case: source 2, item negative" in message
    assert "inputs: n = -3" in message


@pytest.mark.e2e
def test_rows_are_properties_with_their_own_counterexample(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    passed = run(standalone_linker, tmp_path, DIVISION, "--cases=5")
    assert passed.returncode == 0, passed.stdout + passed.stderr
    assert "[ten] ... ok (5 cases)" in passed.stdout and "[two] ... ok (5 cases)" in passed.stdout

    failing = DIVISION.replace("== int64(n)", "== int64(n) and (n < 50 or divisor == 2)")
    first = results(run(standalone_linker, tmp_path, failing, "--seed=7", "--format=json"))
    ten = first["floor division reconstructs the input[ten]"]
    assert ten["status"] == "fail"
    assert ten["property"]["seed"] == 7
    assert [*ten["property"]["counterexample"]] == ["n"]
    # The row draws the same values when it is the only one that runs, and the saved failure comes back.
    alone = results(run(standalone_linker, tmp_path, failing, "--seed=7", "--filter=ten", "--format=json"))
    assert alone[ten["name"]]["property"]["counterexample"] == ten["property"]["counterexample"]
    saved = results(run(standalone_linker, tmp_path, failing, "--format=json"))
    assert saved[ten["name"]]["property"]["saved"] is True


@pytest.mark.e2e
def test_lists_arrays_and_one_item_sources(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    program = """const ROWS: array[int64, 2] = ![1, 2]

fn boundaries() -> list[int32]:
    return [-1, 0, 1]

@parametrize(ROWS)
test 'array'(value: int64):
    assert value > 0

@parametrize([[1, 2], []])
test 'a list is one item'(items: list[int32]):
    assert items.len() < 3

@given
@case(boundaries())
test 'roundtrip'(value: int32):
    assert int32(string(value)) == value
"""
    result = run(standalone_linker, tmp_path, program, "--cases=3")
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("array[0]", "array[1]", "a list is one item[0]", "a list is one item[1]", "roundtrip"):
        assert f"test {name} ... ok" in result.stdout


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "message"),
    [
        ("@parametrize([])\ntest 'a'(n: int32):\n    assert true\n", "a source of rows or cases is empty"),
        ("@parametrize({'x[': 1})\ntest 'a'(n: int32):\n    assert true\n", "cannot be a label"),
        (
            "import std.chrono.time as time\n\nfn rows() -> list[int64]:\n    return [time.now().since_epoch().nanoseconds()]\n\n"
            "@parametrize(rows())\ntest 'a'(n: int64):\n    assert true\n",
            "than at discovery",
        ),
        (
            "@parametrize([1])\ntest 'a'(n: int32):\n    assert true\n\ntest 'a[0]':\n    assert true\n",
            "two tests are named 'a[0]'",
        ),
    ],
    ids=["empty", "label", "changed", "duplicate"],
)
def test_a_bad_source_fails_the_run(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, program: str, message: str
) -> None:
    result = run(standalone_linker, tmp_path, program)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "message"),
    [
        ("@parametrize(m=[1])\ntest 'a'(n: int32):\n    assert true\n", "@parametrize names 'm'"),
        (
            "fn one() -> int32:\n    return 1\n\n@inject(one)\n@parametrize(one=[1])\n"
            "test 'a'(one: int32):\n    assert true\n",
            "two sources, @inject and @parametrize",
        ),
        ("@given\ntest 'a':\n    assert true\n", "@given needs a parameter that is generated"),
        ("@given()\ntest 'a'(n: int32):\n    assert true\n", "Write @given without parentheses"),
        ("@case([1])\ntest 'a':\n    assert true\n", "@case needs a parameter that is generated"),
        ("@case(1)\ntest 'a'(n: int32):\n    assert true\n", "must be a list, an array, an iterator or a map"),
        ("@parametrize(['x'])\ntest 'a'(n: int32):\n    assert true\n", "error"),
        ("@parametrize([n])\ntest 'a'(n: int32):\n    assert true\n", "cannot use the parameter 'n'"),
        ("@parametrize([1])\n@parametrize([2])\ntest 'a'(n: int32):\n    assert true\n", "one @parametrize"),
    ],
)
def test_check_rejects_bad_attributes(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, program: str, message: str
) -> None:
    source = tmp_path / "bad_test.sl"
    source.write_text(program, encoding="utf-8")
    result = invoke(standalone_linker, source, "check", str(source))
    assert result.returncode == 1
    assert message in result.stdout + result.stderr


@pytest.mark.e2e
def test_the_table_example_passes(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    example = Path(__file__).resolve().parents[2] / "docs/examples/02-intermediate/20c-table-tests.sl"
    source = tmp_path / "table_example.sl"
    source.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    result = invoke(standalone_linker, source, "test", str(source))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "test total[1] ... ok" in result.stdout


@pytest.mark.e2e
def test_a_test_can_change_the_values_of_a_row_and_of_a_case(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    program = """@parametrize([[1], [2]])
test 'one'(items: list[int32]):
    items.append(3)
    assert items.len() == 2

@parametrize([([[1]], {1, 2})])
test 'two'(nested: list[list[int32]], seen: set[int32]):
    nested.append([2])
    seen.add(3)
    assert nested.len() + seen.len() == 5

@case([[5]])
test 'three'(items: list[int32]):
    items.append(3)
    assert items.len() < 200
"""
    result = run(standalone_linker, tmp_path, program, "--cases=2", "--sanitize=address")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.e2e
def test_async_tests_take_rows_and_cases(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    program = """async fn same(value: int32) -> int32:
    return value

@parametrize([1, 2])
test 'rows'(value: int32):
    assert (await same(value)) == value

@case([7])
test 'cases'(value: int32):
    assert (await same(value)) == value
"""
    result = run(standalone_linker, tmp_path, program, "--cases=2")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.e2e
def test_a_loan_of_a_test_with_cases_names_the_test(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    program = """class Box:
    pub size: int32 = 0

let KEPT: list[Box] = []

fn box() -> Resource[Box]:
    yield Box()

@inject(box)
@case([1])
test 'escape'(n: int32, box: Box):
    KEPT.append(box)
"""
    source = tmp_path / "bad_test.sl"
    source.write_text(program, encoding="utf-8")
    result = invoke(standalone_linker, source, "check", str(source))
    assert result.returncode == 1, result.stdout
    assert "released when 'test 'escape'' ends" in result.stdout + result.stderr


VERIFIED = """@parametrize(expected=[100, 200])
test 'one number'(id: int64, expected: int64):
    assert id != 987654321012345 or expected != 200

@given
@case([1])
test 'with a case'(id: int64):
    assert id != 123456789012345

@parametrize(name=['a'])
test 'text row'(id: int64, name: string):
    assert true
"""


@pytest.mark.e2e
def test_the_solver_is_asked_for_each_row_with_its_values(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    solver = shutil.which("z3")
    if solver is None:
        pytest.skip("needs z3")
    (Path(standalone_linker[1]["PATH"]) / "z3").symlink_to(solver)
    result = run(standalone_linker, tmp_path, VERIFIED, "--verify", "--max-shrinks=0", "--format=json")
    outcomes = results(result)
    assert outcomes["one number[0]"]["status"] == "pass", result.stdout + result.stderr
    assert outcomes["one number[1]"]["property"]["counterexample"] == {"id": "987654321012345"}
    assert outcomes["with a case"]["property"]["counterexample"] == {"id": "123456789012345"}
    assert "verify: 'text row[0]' is not asked" in result.stderr


COLLIDING = """enum Shape:
    Dot
    Circle { radius: float64 }

record Pair:
    left: string
    right: int32 | string

fn rows() -> list[Pair]:
    return [Pair { left: 'a, b', right: 1 }, Pair { left: 'a, b', right: '1' }]

@parametrize(rows())
test 'pairs'(pair: Pair):
    assert false

@parametrize([['a, b'], ['a', 'b']])
test 'strings'(items: list[string]):
    assert false

@parametrize([Shape.Dot, Shape.Circle { radius: -0.0 }])
test 'shapes'(shape: Shape):
    assert false
"""


@pytest.mark.e2e
def test_values_that_print_alike_are_told_apart(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    found = results(run(standalone_linker, tmp_path, COLLIDING, "--format=json", "--sanitize=address"))
    shown = {name: outcome["message"].rsplit("inputs: ", 1)[1] for name, outcome in found.items()}
    assert shown == {
        "pairs[0]": "pair = Pair { left: 'a, b', right: int32(1) }",
        "pairs[1]": "pair = Pair { left: 'a, b', right: '1' }",
        "strings[0]": "items = ['a, b']",
        "strings[1]": "items = ['a', 'b']",
        "shapes[0]": "shape = Shape.Dot",
        "shapes[1]": "shape = Shape.Circle { radius: -0.0 }",
    }


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("first", "second"),
    [("['a, b']", "['a', 'b']"), ("[1]", "['1']")],
    ids=["strings", "union"],
)
def test_a_changed_row_that_prints_alike_fails(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, first: str, second: str
) -> None:
    # The source gives another value in the second process, with the same printed form.
    seen = tmp_path / "seen"
    program = f"""import std.files.fs as fs

fn rows() -> list[list[int32 | string]]:
    if fs.exists('{seen}'):
        return [{second}]
    let _ = fs.write_text('{seen}', 'yes')
    return [{first}]

@parametrize(rows())
test 'changed'(items: list[int32 | string]):
    assert true
"""
    result = run(standalone_linker, tmp_path, program)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "than at discovery" in result.stdout


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("program", "message"),
    [
        (
            "fn rows() -> list[list[list[int32]]]:\n    let one: list[int32] = [1]\n    return [[one, one]]\n\n"
            "@parametrize(rows())\ntest 'shared'(items: list[list[int32]]):\n    assert true\n",
            "twice, a cycle",
        ),
        (
            "class Box:\n    pub size: int32 = 0\n\n@parametrize([Box()])\ntest 'a'(box: Box):\n    assert true\n",
            "A row or a case cannot hold 'Box'",
        ),
        (
            "class Box:\n    pub size: int32 = 0\n\nenum Holder:\n    Full { box: Box }\n\n"
            "@parametrize([Holder.Full { box: Box() }])\ntest 'a'(item: Holder):\n    assert true\n",
            "Box",
        ),
        (
            "fn numbers() -> Iterator[int32]:\n    yield 1\n\n@parametrize([[numbers()]])\n"
            "test 'a'(items: list[Iterator[int32]]):\n    assert true\n",
            "cannot hold an iterator or a task",
        ),
    ],
    ids=["shared", "class", "class in an enum", "nested cursor"],
)
def test_values_that_cannot_be_frozen_are_refused(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, program: str, message: str
) -> None:
    result = run(standalone_linker, tmp_path, program)
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout + result.stderr


@pytest.mark.e2e
def test_the_solver_chooses_no_value_for_a_fixture(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    solver = shutil.which("z3")
    if solver is None:
        pytest.skip("needs z3")
    (Path(standalone_linker[1]["PATH"]) / "z3").symlink_to(solver)
    (tmp_path / "conftest.sl").write_text("export fn base() -> int64:\n    return 5\n")
    program = """@parametrize(expected=[100])
@inject(base)
test 'row'(base: int64, id: int64, expected: int64):
    assert base == 5
    assert id != 987654321012345
"""
    result = run(standalone_linker, tmp_path, program, "--verify", "--max-shrinks=0", "--format=json")
    outcome = results(result)["row[0]"]
    assert outcome["property"]["counterexample"] == {"id": "987654321012345"}, result.stdout


CURSORS = """const NUMBERS = [5, 6]

fn squares() -> Iterator[int32]:
    for n in 1..4:
        yield n * n

fn doubled(n: int64) -> int64:
    return n * 2

fn evens() -> Iterator[int64]:
    let numbers: list[int64] = [1, 2]
    return numbers |> transform(doubled)

fn maybe() -> Iterator[Option[int32]]:
    let items: list[Option[int32]] = [None, 2]
    return iter(items)

@parametrize(squares())
test 'generator'(n: int32):
    assert n > 0

@parametrize(evens())
test 'pipeline'(n: int64):
    assert n % 2 == 0

@parametrize(iter(NUMBERS))
test 'cursor of a constant'(n: int32):
    assert n > 4

@parametrize(maybe())
test 'a None item does not end the cursor'(value: Option[int32]):
    assert value is None or value == 2

async fn same(value: int32) -> int32:
    return value

@parametrize(squares())
test 'async'(n: int32):
    assert (await same(n)) == n

@given
@case(squares())
@case(squares())
test 'cases'(n: int32):
    assert true
"""


@pytest.mark.e2e
def test_an_iterator_is_a_source(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    result = run(standalone_linker, tmp_path, CURSORS, "--cases=2", "--sanitize=address")
    assert result.returncode == 0, result.stdout + result.stderr
    for name in (
        "generator[0]",
        "generator[2]",
        "pipeline[1]",
        "cursor of a constant[1]",
        "a None item does not end the cursor[1]",
        "async[2]",
        "cases",
    ):
        assert f"test {name} ... ok" in result.stdout
    assert "generator[3]" not in result.stdout


ROW = "@parametrize(rows())\ntest 'a'(n: int32):\n    assert true\n"
BAD_CURSORS = {
    "empty": (
        "fn rows() -> Iterator[int32]:\n    let items: list[int32] = []\n    return iter(items)\n",
        "a source of rows or cases is empty",
    ),
    "endless": (
        "fn rows() -> Iterator[int32]:\n    loop true:\n        yield 1\n",
        "a source gives more than 10000 rows or cases",
    ),
    "one too many": (
        "fn rows() -> Iterator[int32]:\n    for n in 0..10001:\n        yield n\n",
        "a source gives more than 10000 rows or cases",
    ),
    "error after rows": (
        "let ITEMS: list[int32] = [1, 2]\n\n"
        "fn changed(n: int32) -> int32:\n    ITEMS.append(n)\n    return n\n\n"
        "fn rows() -> Iterator[int32]:\n    return ITEMS |> transform(changed)\n",
        "a source failed after 1 items",
    ),
    "module cursor": (
        "let SHARED: Iterator[int32] = iter([1, 2])\n\nfn rows() -> Iterator[int32]:\n    return SHARED\n",
        "a source gives a shared cursor",
    ),
    "wrapped module cursor": (
        "let SHARED: Iterator[int32] = iter([1, 2])\n\nfn rows() -> Iterator[int32]:\n    return SHARED |> take(1)\n",
        "a source gives a shared cursor",
    ),
    "kept by a factory": (
        "let KEPT: list[Iterator[int32]] = []\n\nfn rows() -> Iterator[int32]:\n"
        "    if KEPT.len() == 0:\n        KEPT.append(iter([1, 2]))\n    return KEPT.get(0)\n",
        "a source gives a shared cursor",
    ),
    "too large": (
        "fn rows() -> Iterator[tuple[string, int32]]:\n    let parts: list[string] = []\n"
        "    for i in 0..1048576:\n        parts.append('x')\n    let text = ''.join(parts)\n"
        "    loop true:\n        yield (text, 1)\n",
        "more than 64 MiB of encoded inputs",
    ),
}


@pytest.mark.e2e
@pytest.mark.parametrize("case", BAD_CURSORS)
def test_a_bad_cursor_fails_the_run(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, case: str) -> None:
    factory, message = BAD_CURSORS[case]
    test = ROW.replace("n: int32", "text: string, n: int32") if case == "too large" else ROW
    result = run(standalone_linker, tmp_path, f"{factory}\n{test}")
    assert result.returncode == 1, result.stdout + result.stderr
    assert message in result.stdout, result.stdout + result.stderr


@pytest.mark.e2e
def test_a_module_cursor_is_not_a_source(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    program = "let SHARED: Iterator[int32] = iter([1])\n\n@parametrize(SHARED)\ntest 'a'(n: int32):\n    assert true\n"
    result = run(standalone_linker, tmp_path, program)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "a source gives a shared cursor" in result.stdout
