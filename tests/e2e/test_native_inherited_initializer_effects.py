"""Only the selected field initializer contributes to the constructor effects."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("shadow", [False, True])
def test_inherited_input_only_blocks_when_the_field_is_retained(tmp_path: Path, shadow: bool) -> None:
    field = "text: string = 'ready'" if shadow else "extra: int32 = 0"
    source = f"""class Parent:
    text: string = input()
class Child(Parent):
    {field}
    pub fn read(self) -> string:
        return self.text
fn make() -> Child:
    return Child()
fn main() -> None:
    let callback: Callable[Child] = make
    print(callback().read())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if shadow:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "ready\n"
    else:
        assert result.returncode != 0
        assert "Blocking" in result.stderr
