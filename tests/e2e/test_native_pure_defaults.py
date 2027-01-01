"""A derived default is pure only if the initializers and implicit calls it runs are pure."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


START = """fn noisy() -> int32:
    print('x')
    return 1
class Loud:
    pub static fn default() -> Self:
        print('x')
        return Loud()
@derive(Default)
class Held:
    pub loud: Loud
@derive(Default)
class Filled:
    pub x: int32 = noisy()
@derive(Default)
record Kept:
    x: int32 = noisy()
pure fn make[T: Default]() -> T:
    return T.default()
"""


@pytest.mark.parametrize(
    "call",
    [
        "Held.default()",
        "Filled.default()",
        "Kept.default()",
        "tuple[Kept, int32].default()",
        "array[Loud, 2].default()",
        "make[Held]()",
        "make[Kept]()",
    ],
)
def test_implicit_defaults_call_effectful_code(tmp_path: Path, call: str) -> None:
    source = (
        START
        + f"""pure fn f() -> int32:
    let a = {call}
    return 1
fn main() -> None:
    print(f())
"""
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr


def test_empty_containers_do_not_construct_their_members(tmp_path: Path) -> None:
    source = (
        START
        + """pure fn f() -> int32:
    let a = list[Loud].default()
    let b = make[Option[Loud]]()
    return 1
fn main() -> None:
    print(f())
"""
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n"


@pytest.mark.parametrize("kind", ["Loud", "Kept", "tuple[Kept, int32]"])
def test_protocol_uses_each_instantiations_default(tmp_path: Path, kind: str) -> None:
    source = (
        START
        + f"""protocol Maker:
    pure fn run(self) -> int32
class Box[T: Default]:
    pub pure fn run(self) -> int32:
        let a = T.default()
        return 1
pure fn go(maker: Maker) -> int32:
    return maker.run()
fn main() -> None:
    print(go(Box[int32]()))
    print(go(Box[{kind}]()))
"""
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0393" in result.stderr
    assert "'Box' does not fit 'Maker': 'Box.run' is not pure" in result.stderr
    assert f"program.sl:{source.count(chr(10))}:14" in result.stderr
