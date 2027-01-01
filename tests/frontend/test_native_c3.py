"""Check displaced base fields and cooperative dispatch in native C3 layouts."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_uses_c3_for_super_and_displaced_base_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Root:
    fn describe() -> string:
        return 'root'

class Left(Root):
    left: string = 'left'

    override fn describe() -> string:
        return `{super.describe()}/{self.left}`

    fn replace(next_label: string):
        self.left := next_label

class Right(Root):
    right: string = 'right'

    override fn describe() -> string:
        return `{super.describe()}/{self.right}`

class Diamond(Left, Right):
    override fn describe() -> string:
        return `{super.describe()}/diamond`

fn change(base: Left):
    print(base.describe())
    base.replace('changed')
    print(base.describe())

fn main():
    change(Left())
    change(Diamond())
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "root/left\nroot/changed\nroot/right/left/diamond\nroot/right/changed/diamond\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_runs_cooperative_constructors_once_in_c3_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Root:
    pub root: int32

    fn new(root: int32 = 3):
        print('root')
        self.root = root

class Left(Root):
    pub left: int32

    fn new(left: int32):
        super(root=left)
        print('left')
        self.left = left

class Right(Root):
    pub right: int32

    fn new(right: int32):
        super()
        print('right')
        self.right = right

class Diamond(Left, Right):
    fn new(left: int32, right: int32):
        super(left=left, right=right)
        print('diamond')

fn main():
    let instance = Diamond(left=8, right=5)
    print(instance.root)
    print(instance.left)
    print(instance.right)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "root\nright\nleft\ndiamond\n3\n8\n5\n", "")
