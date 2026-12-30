"""Compare native safety findings through the same compiled source fixtures."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.frontend.test_native_lint import run_lint

ROOT = Path(__file__).resolve().parents[2]

FOLDER = """class Folder:
    pub parent: Option[Folder] = None
    pub children: list[Folder] = []
    pub named: map[string, Folder] = {}

fn change(a: Folder, b: Folder, choice: bool) -> None:
"""


def reference(folder: Path) -> list[dict[str, object]]:
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    environment.pop("SIGIL_NATIVE_FRONTEND", None)
    environment.pop("SIGIL_NATIVE_CODEGEN", None)
    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "lint", "--format=json", "main.sl"],
        cwd=folder,
        env=environment,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    return json.loads(result.stdout)["diagnostics"]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("a.children.append(b)\nb.parent := a", 1),
        ("b.parent := a\na.named.set('b', b)", 1),
        ("a.children.append(b)\nb.children.append(a)", 1),
        ("a.parent := a", 1),
        ("for c in [b]:\n    c.parent := a\n    a.children.append(c)", 1),
        ("a.parent := b\nfor b in [a]:\n    b.parent := a", 0),
        ("a.parent := b\nfor a in [b]:\n    b.parent := a", 0),
        ("a.parent := b\nfor i, b in [a]:\n    b.parent := a", 0),
        ("a.parent := b\nfor c in [a]:\n    b.parent := a", 1),
        ("a.parent := b\nif choice:\n    b.parent := a", 1),
        ("if choice:\n    a.parent := b\nelse:\n    b.parent := a", 0),
        ("for c in [b]:\n    c.parent := a\na.children.append(b)", 0),
        ("a.parent := b\nb.parent := a\nb.parent := None", 0),
        ("a.children.append(b)\nb.parent := a\na.children.clear()", 0),
        ("a.parent := b\nlet undo = lambda => b.children.append(a)\nundo()", 0),
    ],
)
def test_native_reference_cycles_match_python(native_codegen: Path, tmp_path: Path, body: str, expected: int) -> None:
    source = FOLDER + "".join(f"    {line}\n" for line in body.splitlines())
    (tmp_path / "main.sl").write_text(source)
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    observed = [item for item in json.loads(result.stdout)["diagnostics"] if item["rule"] == "reference-cycle"]
    assert len(observed) == expected
    assert observed == [item for item in reference(tmp_path) if item["rule"] == "reference-cycle"]


def test_native_sqlite_parameter_lint_matches_python(native_codegen: Path, tmp_path: Path) -> None:
    source = """import std.data.sqlite as sqlite

class Lookup:
    pub fn query(self, sql: string) -> string:
        return sql

fn queries(db: sqlite.Database, other: Lookup, value: int64) -> Result[None, Error]:
    let _ = try db.query(`SELECT {value}`)
    let _ = try db.query(values=[value], sql=`SELECT {value}`)
    let _ = try db.query(`SELECT 1`)
    let _ = try db.query('SELECT ?', [value])
    let _ = other.query(`SELECT {value}`)
    return Ok(None)
"""
    (tmp_path / "main.sl").write_text(source)
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    findings = json.loads(result.stdout)["diagnostics"]
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    observed = [item for item in findings if item["rule"] == "sql-template"]
    assert [item["line"] for item in observed] == [8, 9]
    assert observed == [item for item in reference(tmp_path) if item["rule"] == "sql-template"]


NET = "import std.network.net as net\n"
LISTEN = """async fn serve_forever() -> Result[None, Error]:
    let listener = try await net.listen('127.0.0.1', 0)
    net.stop(listener)
    return Ok(None)
"""
WEB = """async fn answer(request: Request) -> Result[Response, Error]:
    return Ok(text('x'))
async fn main() -> Result[None, Error]:
    print(1)
    try await {call}
    return Ok(None)
"""
SYNC = """fn answer(request: Request) -> Result[Response, Error]:
    return Ok(text('x'))
fn main() -> Result[None, Error]:
    print(1)
    try {call}
    return Ok(None)
"""
BOX = """class Box:
    a: int64
    fn new(a: int64):
        self.a = a
"""


def with_server(body: str) -> str:
    return NET + body + LISTEN


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (with_server("fn f() -> None:\n    print(1)\n    print(2)\n"), 1),
        (with_server("fn f() -> None:\n    print(\n        1)\n"), 1),
        (with_server("fn f() -> None:\n    let show = lambda => print('x')\n"), 1),
        (with_server("fn f() -> None:\n    1 |> print()\n"), 1),
        (with_server("fn f() -> None:\n    1 |> print\n"), 0),
        (with_server("fn f() -> None:\n    print[int64](1)\n"), 1),
        (with_server("fn show[T](x: T) -> None:\n    print(x)\n"), 1),
        (with_server("fn f(x: None = print('a')) -> None:\n    return None\n"), 0),
        (with_server("fn g() -> Result[None, Error]:\n    try:\n        print('x')\n    catch e:\n"
                     "        print('y')\n    return Ok(None)\n"), 1),
        (with_server("fn g(v: int64) -> None:\n    match v:\n        0 => print('a')\n        _ => print('b')\n"), 1),
        (with_server(BOX + "        print(a)\n"), 1),
        (with_server(BOX + "    pub fn show(self) -> None:\n        print(self.a)\n"), 1),
        # A method with the name `print` counts in the reference; a function with that name does not.
        (with_server(BOX + "    pub fn print(self) -> None:\n        return None\nfn f() -> None:\n    Box(1).print()\n"), 1),
        (with_server("fn print(x: string) -> None:\n    return None\nfn f() -> None:\n    print('a')\n"), 0),
        ("fn listen() -> None:\n    return None\nfn main() -> None:\n    listen()\n    print(1)\n", 0),
        ("from std.network.net import listen as open_port, stop\nasync fn main() -> Result[None, Error]:\n"
         "    print(1)\n    stop(try await open_port('127.0.0.1', 0))\n    return Ok(None)\n", 1),
        # A piped server call is not resolved by the reference.
        ("import std.network.net as net\nasync fn main() -> Result[None, Error]:\n    print(1)\n"
         "    net.stop(try await ('127.0.0.1' |> net.listen(0)))\n    return Ok(None)\n", 0),
        ("from std.network.http import serve, Request, Response, text\n" + WEB.format(call="serve(answer)"), 1),
        ("from std.network.http import serve as web, Request, Response, text\n" + WEB.format(call="web(answer)"), 1),
        ("import std.network.http as http\nfrom std.network.http import Request, Response, text\n"
         + WEB.format(call="http.serve(answer)"), 1),
        ("from std.network.http import serve, Request, Response, text\n" + WEB.format(call="(answer |> serve())"), 0),
        ("from std.network.http import serve_on, Request, Response, text\nimport std.network.net as net\n"
         "async fn answer(request: Request) -> Result[Response, Error]:\n    return Ok(text('x'))\n"
         "async fn run(listener: net.TcpListener) -> Result[None, Error]:\n    print(1)\n"
         "    try await serve_on(answer, listener)\n    return Ok(None)\n", 1),
        ("from std.network.http_sync import serve, Request, Response, text\n" + SYNC.format(call="serve(answer)"), 1),
        ("import std.network.http_sync as http\nfrom std.network.http_sync import Request, Response, text\n"
         + SYNC.format(call="http.serve(answer)"), 1),
    ],
)
def test_native_server_print_lint_matches_python(
    native_codegen: Path, tmp_path: Path, source: str, expected: int
) -> None:
    (tmp_path / "main.sl").write_text(source)
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    observed = [item for item in json.loads(result.stdout)["diagnostics"] if item["rule"] == "print-in-server"]
    assert observed == [item for item in reference(tmp_path) if item["rule"] == "print-in-server"]
    assert len(observed) == expected


@pytest.mark.parametrize(
    ("manifest", "program", "status"),
    [
        ('[lint]\ndeny = ["print-in-server"]\n', "    print(1)\n", 1),
        ('[lint]\nallow = ["print-in-server"]\n', "    print(1)\n", 0),
        ("", "    print(1)  # sigil-lint: allow(print-in-server)\n", 0),
        ("", "    # sigil-lint: allow(print-in-server)\n    print(1)\n", 0),
    ],
)
def test_native_server_print_levels_match_python(
    native_codegen: Path, tmp_path: Path, manifest: str, program: str, status: int
) -> None:
    (tmp_path / "sigil.toml").write_text('[package]\nname = "example"\nversion = "0.1.0"\n' + manifest)
    (tmp_path / "main.sl").write_text(with_server("fn f() -> None:\n" + program))
    native = run_lint(native_codegen, tmp_path, "main.sl")
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    environment.pop("SIGIL_NATIVE_FRONTEND", None)
    environment.pop("SIGIL_NATIVE_CODEGEN", None)
    python = subprocess.run(
        [sys.executable, "-m", "src.cli", "lint", "main.sl"],
        cwd=tmp_path,
        env=environment,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert (native.returncode, native.stdout, native.stderr) == (python.returncode, python.stdout, python.stderr)
    assert native.returncode == status
