"""The native frontend with Python code generation must not build a program without one of its checks."""

from pathlib import Path

import pytest

from src import main as compiler

PROGRAMS = {
    "function": "fn half(x: int32) -> int32:\n    requires x > 0\n    return x // 2\n\n"
    "fn main() -> None:\n    for v in [-4]:\n        print(half(v))\n",
    "record": "record P:\n    a: int32\n    invariant a > 0\n\nfn main() -> None:\n    for v in [-4]:\n        print(P { a: v }.a)\n",
    "loop": "fn main() -> None:\n    let i = 0\n    loop i < 3:\n        invariant i < 2\n        i += 1\n",
    "refinement": "type Positive = int32 where value > 0\n\nfn main() -> None:\n    print(1)\n",
}


@pytest.mark.parametrize("source", PROGRAMS.values(), ids=PROGRAMS)
def test_a_program_with_a_check_is_rejected(
    native_frontend: None, tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    path = tmp_path / "main.sl"
    path.write_text(source)
    assert compiler.main([str(path)]) == 1
    assert "contracts and refinement types are not supported" in capsys.readouterr().err
    assert not (tmp_path / "build" / "main").exists()
