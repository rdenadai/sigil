"""The precision and the range of float literals, for docs/examples/01-basics/03-primitive-types.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_a_literal_equals_a_union_that_holds_it(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: Union[float32, string] = 3.14
    print(3.14 == value)
    print(3.14 != value)
    print(2.7 == value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["true", "false", "false"]
