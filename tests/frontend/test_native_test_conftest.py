"""Shared fixtures and generators in `conftest.sl` (SEP-122)."""

import json
import shutil
from pathlib import Path

import pytest

from tests.frontend.native_linker import invoke

SHARED = """from std.language.testing import Draw

export fn cart() -> list[int32]:
    let items: list[int32] = []
    return items

export fn price() -> int32 & {Draw}:
    return perform Draw.int32(0, 100)

export fn cases() -> list[int32]:
    return [0, 100]

@inject(cart)
export fn filled(cart: list[int32]) -> int64:
    cart.append(1)
    return cart.len()

fn hidden() -> int32:
    return 1
"""

TESTS = """@inject(cart)
@given(amount=price())
@case(cases())
test 'adding'(cart: list[int32], amount: int32):
    cart.append(amount)
    assert cart.len() == 1

@inject(filled)
test 'shared dependency'(filled: int64):
    assert filled == 1
"""


def write(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")
    return folder / name


@pytest.mark.e2e
def test_a_test_beside_a_conftest_uses_its_names(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    write(tmp_path / "suite", "conftest.sl", SHARED)
    source = write(tmp_path / "suite", "cart_test.sl", TESTS)
    checked = invoke(standalone_linker, source, "check", str(source))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    result = invoke(standalone_linker, source, "test", str(source.parent))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed, 0 failed" in result.stdout


@pytest.mark.e2e
def test_a_project_searches_up_to_its_root_and_the_nearest_wins(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    project = tmp_path / "shop"
    write(project, "sigil.toml", '[package]\nname = "shop"\n')
    write(
        project,
        "conftest.sl",
        "export fn answer() -> int32:\n    return 1\n\nexport fn outer() -> int32:\n    return 5\n",
    )
    write(project / "tests", "conftest.sl", "export fn answer() -> int32:\n    return 2\n")
    source = write(
        project / "tests",
        "near_test.sl",
        "@inject(answer, outer)\ntest 'nearest'(answer: int32, outer: int32):\n    assert answer == 2\n    assert outer == 5\n",
    )
    result = invoke(standalone_linker, source, "test", str(source))
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("shared", "body", "message"),
    [
        (SHARED, "test 'a':\n    assert price() == 1\n", "price"),
        (SHARED, "@inject(hidden)\ntest 'a'(hidden: int32):\n    assert true\n", "hidden"),
        ("print('x')\n", "test 'a':\n    assert true\n", "holds only declarations"),
    ],
    ids=["body", "private", "statement"],
)
def test_shared_names_stay_in_the_attributes(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path, shared: str, body: str, message: str
) -> None:
    write(tmp_path / "suite", "conftest.sl", shared)
    source = write(tmp_path / "suite", "bad_test.sl", body)
    result = invoke(standalone_linker, source, "check", str(source))
    assert result.returncode == 1, result.stdout
    assert message in result.stdout + result.stderr


INJECTED = """import std.chrono.time as time

class Box:
    pub size: int32 = 3

fn box() -> Box:
    return Box()

fn managed() -> Resource[int32]:
    yield 1

fn items() -> list[int32]:
    let found: list[int32] = []
    return found

async fn limit() -> int32:
    return 5

@inject(box)
test 'class fixture'(box: Box, n: int32):
    assert n != 1234567

@inject(items)
test 'list fixture'(items: list[int32], n: int32):
    assert n != 4567890

@inject(managed)
test 'managed fixture'(managed: int32, n: int32):
    assert n != 3456789

@inject(limit)
test 'async provider'(limit: int32, n: int32):
    assert n != 2345678

@inject(box)
test 'reads the fixture'(box: Box, n: int32):
    assert box.size == 3
    assert n != 7654321

test 'async body'(n: int32):
    await time.sleep(time.seconds(0.0))
    assert n == n
"""


@pytest.mark.e2e
def test_the_solver_searches_the_generated_parameters_beside_fixtures(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    solver = shutil.which("z3")
    if solver is None:
        pytest.skip("needs z3")
    (Path(standalone_linker[1]["PATH"]) / "z3").symlink_to(solver)
    source = write(tmp_path, "inject_test.sl", INJECTED)
    result = invoke(
        standalone_linker, source, "test", "--verify", "--max-shrinks=0", "--no-replay", "--format=json", str(source)
    )
    found = {item["name"]: item.get("property", {}) for item in json.loads(result.stdout)["results"]}
    for name, value in (
        ("class fixture", "1234567"),
        ("list fixture", "4567890"),
        ("managed fixture", "3456789"),
        ("async provider", "2345678"),
    ):
        assert found[name].get("counterexample") == {"n": value}, result.stdout + result.stderr
    # A test that the solver cannot read says so.
    for name in ("reads the fixture", "async body"):
        assert f"verify: '{name}' is not asked: the solver cannot read the test" in result.stderr


@pytest.mark.e2e
def test_only_a_test_binary_has_the_bodies_of_tests(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = write(
        tmp_path,
        "program.sl",
        "fn base() -> int32:\n    return 5\n\n@inject(base)\ntest 'a'(base: int32):\n"
        "    assert base == 5, 'fixture body'\n\n@parametrize([1])\ntest 'b'(x: int32):\n"
        "    assert x == 1, 'row body'\n\nfn main() -> None:\n    print(1)\n",
    )
    built = invoke(standalone_linker, source, "build", str(source), "--build-dir", str(tmp_path / "out"))
    assert built.returncode == 0, built.stdout + built.stderr
    binary = (tmp_path / "out" / "program").read_bytes()
    assert b"fixture body" not in binary and b"row body" not in binary
