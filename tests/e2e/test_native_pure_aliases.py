"""Observable writes through values returned by a call or iterator."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    "declarations",
    [
        """class Box:
    pub names: list[int32] = []
class Pair:
    pub left: Box = Box()
    pub right: Box = Box()
fn share(pair: Pair) -> None:
    let box = Box()
    pair.left := box
    pair.right := box
pure fn bad(xs: list[int32]) -> None:
    let pair = Pair()
    share(pair)
    pair.left.names := xs
    pair.right.names.append(2)
""",
        """class Box:
    pub names: list[int32] = []
pure fn bad(xs: list[int32]) -> Result[int32, PipelineError]:
    let box = Box()
    box.names := xs
    let map_of_boxes = {'first': box}
    for entry in iter(map_of_boxes):
        entry.value.names.append(1)
    return Ok(1)
""",
        """class Tx:
    @finishes
    pub fn commit(self) -> int32:
        return 1
pure fn bad(xs: Tx) -> int32:
    return xs.commit()
""",
        """class Leaf:
    pub values: list[int32] = []
class Pair:
    pub child: Leaf = Leaf()
fn link(pair: Pair, leaf: Leaf) -> None:
    pair.child := leaf
fn keep(pair: Pair, leaf: Leaf) -> None:
    return
pure fn bad(xs: Leaf) -> None:
    let choose = keep
    for i in range(3):
        let pair = Pair()
        choose(pair, xs)
        pair.child.values.append(1)
        choose := link
""",
    ],
    ids=["returned-fields", "map-iterator", "finish-receiver", "loop-callee"],
)
def test_indirect_parameter_change_breaks_purity(tmp_path: Path, declarations: str) -> None:
    result = run_program(tmp_path, declarations + "fn main() -> None:\n    print(1)\n", capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "'bad' is declared pure but changes its parameter 'xs'" in result.stderr


@pytest.mark.parametrize("supplied", [False, True])
def test_enum_field_initializer_runs_only_when_omitted(tmp_path: Path, supplied: bool) -> None:
    source = """let seen: list[int32] = []
fn bump(x: int32) -> int32:
    seen.append(x)
    return x
enum Shape:
    Square { size: int32 = bump(1) }
pure fn make() -> Shape:
    return Shape.Square {DEFAULT}
fn main() -> None:
    print(1)
""".replace("DEFAULT", " size: 1 " if supplied else "")
    result = run_program(tmp_path, source, capture_native_output=True)
    if supplied:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
    else:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "changes the module variable 'seen'" in result.stderr


@pytest.mark.parametrize("borrowed", [False, True])
def test_clone_takes_its_aliases_from_the_method_body(tmp_path: Path, borrowed: bool) -> None:
    point = """class Point:
    pub x: int32 = 1
"""
    if borrowed:
        point += """    pub fn clone(self) -> Point:
        return self
"""
    else:
        point = "@derive(Cloneable)\n" + point
    source = (
        point
        + """
pure fn change(p: Point) -> int32:
    let copy = clone(p)
    copy.x := 2
    return copy.x
fn main() -> None:
    print(change(Point()))
"""
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    if borrowed:
        assert result.returncode != 0
        assert "E0391" in result.stderr
        assert "'change' is declared pure but changes its parameter 'p'" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"


@pytest.mark.parametrize("before", [False, True])
def test_fresh_result_retains_the_order_of_field_writes(tmp_path: Path, before: bool) -> None:
    assign = "box.items := supplied"
    mutate = "box.items.append(2)"
    first, second = (assign, mutate) if before else (mutate, assign)
    source = f"""class Box:
    pub items: list[int32] = []
fn make() -> Box:
    return Box()
pure fn count(supplied: list[int32]) -> int64:
    let box = make()
    {first}
    {second}
    return box.items.len()
fn main():
    print(count([1]))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if before:
        assert result.returncode != 0
        assert "E0391" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
