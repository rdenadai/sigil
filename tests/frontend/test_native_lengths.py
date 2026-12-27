"""Exercise lengths on managed and fixed-size values in the standalone compiler."""

from pathlib import Path
import os
import subprocess

from src import main as compiler
from src.cli.toolchain import LinkOptions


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
