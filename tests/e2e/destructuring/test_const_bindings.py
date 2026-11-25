"""Const binding coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_const_initializer_once_and_reexport(tmp_path):
    (tmp_path / "state.sl").write_text("""fn values() -> tuple[string, int32, int32]:
    print('once')
    return (`hello {42}`, 2, 3)
export const (text, ...rest) = values()
""")
    (tmp_path / "facade.sl").write_text("from state import text, rest\nexport text, rest\n")
    run_asan(tmp_path, """from facade import text, rest
fn main() -> None:
    const (left, right, ...empty) = rest
    const () = empty
    print(text)
    print(left)
    print(right)
""", "once\nhello 42\n2\n3\n")
