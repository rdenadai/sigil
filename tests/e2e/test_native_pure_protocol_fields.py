"""Protocol field checking preserves callable effects at the point of conversion."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("signature", "code"), [("fn go(x: Holder)", "E0305"), ("fn go[T: Holder](x: T)", "E0304")])
def test_inherited_field_preserves_the_callable_promise(tmp_path: Path, signature: str, code: str) -> None:
    source = f"""fn noisy(x: int32) -> int32:
    print(x)
    return x
protocol Base:
    f: list[Callable[int32, int32] & {{}}]
protocol Holder(Base):
    ...
class Box:
    pub f: list[Callable[int32, int32]] = [noisy]
{signature} -> int32:
    return 1
print(go(Box()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert code in result.stderr
    assert "Protocol 'Base' field 'f' has incompatible type" in result.stderr
    assert "The protocol declares list[callable & {}] and 'Box' has list[callable]" in result.stderr
