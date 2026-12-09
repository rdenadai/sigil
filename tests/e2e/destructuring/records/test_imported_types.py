"""Imported record layouts and generics for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.native_harness import run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_imported_generic_method_returns_generic_record(tmp_path):
    (tmp_path / "state.sl").write_text("""export record Box[T]:
    value: T
export class Factory:
    pub fn wrap[T](value: T) -> Box[T]:
        return Box[T] { value: value }
""")
    run_asan(
        tmp_path,
        """import state
fn main() -> None:
    let factory = state.Factory()
    let box = factory.wrap(2i)
    print(box.value)
""",
        "0+2i\n",
    )


def test_imported_generic_method_destructures_private_record(tmp_path):
    (tmp_path / "state.sl").write_text("""record Box[T]:
    value: T
export class Factory:
    pub fn get[T](value: T) -> T:
        let Box { value: item } = Box[T] { value: value }
        return item
""")
    run_asan(
        tmp_path,
        """import state
fn main() -> None:
    let factory = state.Factory()
    print(factory.get(42))
""",
        "42\n",
    )


def test_imported_generic_record_inside_specialized_function(tmp_path):
    (tmp_path / "state.sl").write_text("""export record Box[T]:
    value: T
export fn make[T](value: T) -> Box[T]:
    return Box[T] { value: value }
""")
    run_asan(
        tmp_path,
        """from state import Box, make
fn unwrap[T](value: T) -> T:
    let Box { value: inner } = make(value)
    return inner
fn main() -> None:
    let value = unwrap(`hello {42}`)
    print(value)
""",
        "hello 42\n",
    )


def test_imported_record_name_does_not_collide_with_local_generic(tmp_path):
    (tmp_path / "model.sl").write_text("""record Cell:
    value: int32
export fn answer() -> int32:
    return 42
""")
    run_asan(
        tmp_path,
        """from model import answer
record Cell[T]:
    value: T
fn main() -> None:
    print(answer())
""",
        "42\n",
    )


def test_imported_generic_class_method_discovers_local_record_layout(tmp_path):
    (tmp_path / "model.sl").write_text("""record Box[T]:
    value: T
export class Factory[T]:
    pub fn get(value: T) -> T:
        let Box { value: item } = Box[T] { value: value }
        return item
""")
    run_asan(
        tmp_path,
        """import model
fn main() -> None:
    print(model.Factory[int32]().get(42))
""",
        "42\n",
    )
