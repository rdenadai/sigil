"""The native compiler leaves out of the standard modules what the reference does (src/unused_std.py)."""

from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]

DOCUMENTS = """\
import std.formats.json as json
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Item:
    name: string
    count: int32 = 3

fn main() -> None:
    match json.parse('{"name": "a"}'):
        Ok(value) => print(Item.from_json(value))
        Err(error) => print(error)
    print(Item { name: 'b', count: 4 }.to_json())
    let numbers: list[int32] = [1, 2]
    print(numbers.to_json())
"""

# Methods that only the compiler, a protocol or another method of the module names.
METHODS = """\
import std.formats.toml as toml
import std.formats.regex as regex
from std.formats.csv import parse
from std.formats.url import parse as parse_url
from std.data.collections import PersistentVector

fn main() -> None:
    print(toml.parse('a = 1'))
    print(regex.compile(r'b+').find('abbc') is None)
    print(parse('a,b\\n1,2'))
    print(parse_url('http://localhost:80/x?y=1'))
    let numbers = PersistentVector([1]).append(2)
    print(numbers)
    for item in numbers.to_list():
        print(item)
"""

# Without the word that names its certificate, a server has no TLS and does not link OpenSSL.
LISTENER = """\
import std.network.http as http
from std.network.http import Request, Response, text

async fn answer(request: Request) -> Result[Response, Error]:
    return Ok(text('a'))

async fn main() -> None:
    print(await http.serve(answer, '127.0.0.1', 0, false, 'missing.pem', 'missing.key'))
"""


def outcome(command: list[str | Path], folder: Path, environment: dict[str, str] | None = None) -> tuple[int, str]:
    done = subprocess.run(
        command, cwd=folder, env=environment, capture_output=True, text=True, timeout=300, check=False
    )
    return done.returncode, done.stdout


@pytest.mark.parametrize("source", [DOCUMENTS, METHODS, LISTENER], ids=["documents", "methods", "listener"])
def test_program_behaves_as_with_the_reference(
    standalone_linker: tuple[Path, dict[str, str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    # The program runs, so it needs a compiler that links.
    native_compiler, environment = standalone_linker
    # The reference cannot use the native frontend for a program with contracts and refinements.
    monkeypatch.delenv("SIGIL_NATIVE_FRONTEND", raising=False)
    monkeypatch.delenv("SIGIL_NATIVE_CODEGEN", raising=False)
    folders = [tmp_path / "native", tmp_path / "reference"]
    for folder in folders:
        folder.mkdir()
        (folder / "program.sl").write_text(source, encoding="utf-8")
    reference = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); "]
    reference[2] += "from src.cli.command import main; sys.exit(main(sys.argv[1:]))"
    native = outcome([native_compiler, "run", "program.sl"], folders[0], environment)
    assert native == outcome([*reference, "run", "program.sl"], folders[1])
    assert native[0] == 0


def test_an_import_alone_adds_little(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    native_compiler, environment = standalone_linker
    sizes = []
    for name, first in {"plain": "", "importing": "import std.formats.json as json\n"}.items():
        (tmp_path / f"{name}.sl").write_text(f"{first}fn main() -> None:\n    print(1)\n", encoding="utf-8")
        subprocess.run([native_compiler, "build", f"{name}.sl"], cwd=tmp_path, env=environment, check=True)
        sizes.append((tmp_path / "build" / name).stat().st_size)
    # The whole module makes a program several times larger.
    assert sizes[1] < 2 * sizes[0]
