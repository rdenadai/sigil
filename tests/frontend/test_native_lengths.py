"""Exercise lengths on managed and fixed-size values in the standalone compiler."""

from pathlib import Path
import os
import subprocess

from src import main as compiler
from src.cli.toolchain import LinkOptions
from tests.frontend.test_native_objects import build_and_run


def test_native_builtin_length_counts_scalars_and_evaluates_fixed_values(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "lengths.sl"
    source.write_text(
        """fn make_tuple() -> tuple[int32, string]:
    print('tuple used')
    return (7, 'é')

fn make_array() -> array[int32, 2]:
    print('array used')
    return ![3, 4]

fn main() -> None:
    print(len('Aé\\u{0000}🙂'))
    print(len(make_tuple()))
    print(len(make_array()))
    print(len([3, 4, 5]))
    print(len({1: 'one'}))
    print(len({1, 1, 2}))
""",
        encoding="utf-8",
    )
    obj = tmp_path / "lengths.o"
    executable = tmp_path / "lengths"
    build = subprocess.run(
        [native_codegen, "compile-object", source, obj],
        env=os.environ | {"PATH": ""},
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert build.returncode == 0, build.stderr
    assert compiler.link_program(obj, executable, tmp_path, LinkOptions(), sanitize=True)
    result = subprocess.run([executable], check=False, capture_output=True, text=True, timeout=20)
    assert (result.returncode, result.stdout, result.stderr) == (0, "4\ntuple used\n2\narray used\n2\n3\n1\n2\n", "")


def test_native_builtin_length_dispatches_virtual_and_protocol_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Sized:
    fn len(self) -> int64:
        ...

class Base:
    pub fn len(self) -> int64:
        return 3

class Derived(Base):
    pub override fn len(self) -> int64:
        return 7

fn make() -> Derived:
    print('made')
    return Derived()

fn from_base(value: Base) -> int64:
    return len(value)

fn from_protocol(value: Sized) -> int64:
    return len(value)

fn main():
    print(len(make()))
    print(from_base(Derived()))
    print(from_protocol(Derived()))
    print(Derived() |> len)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "made\n7\n7\n7\n7\n", "")
