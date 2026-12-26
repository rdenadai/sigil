"""Check that the Sigil backend preserves protocol dispatch and error ownership."""

from pathlib import Path
import subprocess

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_propagates_protocol_errors_across_modules(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "checks.sl").write_text(
        """module checks
export record Invalid:
    message: string
    code: int32
export fn checked(value: int32) -> Result[int32, Invalid]:
    if value < 0:
        return Err(Invalid { message: `failed {value}`, code: value })
    return Ok(value + 1)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from checks import Invalid, checked
fn calculate(value: int32) -> Result[int32, Error]:
    return Ok(try checked(value))
fn describe(error: Error) -> string:
    if error is Invalid:
        print(error.code)
    return match error:
        Invalid { message, code } => `{message} ({code})`
        _ => error.message
fn main() -> Result[None, Error]:
    let number = try calculate(4)
    print(number)
    print(match calculate(-2):
        Ok(_) => 'unexpected success'
        Err(error) => describe(error))
    let _ = try checked(-9)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        1,
        "5\n-2\nfailed -2 (-2)\n",
        "error: failed -9\n",
    )


@pytest.mark.e2e
def test_native_codegen_dispatches_protocol_parents_and_copies_class_fields(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    name: string
protocol Described(Named):
    fn describe(self, prefix: string) -> string
class Entry:
    pub name: string
    fn new(self, name: string):
        self.name = name
    pub fn describe(self, prefix: string) -> string:
        return `{prefix}{self.name}`
fn parent(value: Described) -> Named:
    return value
fn visit(item: Named) -> string:
    return match item:
        entry: Entry => entry.describe('entry ')
        _ => item.name
fn main():
    let value: Described = Entry(`name {1}`)
    let snapshot = (value, 7)
    let alias = parent(value)
    alias.name := `name {2}`
    print(visit(alias))
    print(value.describe('live '))
    print(match snapshot:
        (saved, _) => saved.describe('snapshot '))
    print(match snapshot:
        (_, number) => number)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "entry name 2\nlive name 2\nsnapshot name 1\n7\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_reports_a_class_error_from_async_main(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Failure:
    pub message: string
    fn new(self, message: string):
        self.message = message
async fn reject(number: int32) -> Result[None, Failure]:
    return Err(Failure(`task {number} failed`))
async fn main() -> Result[None, Error]:
    let _ = try await reject(6)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "error: task 6 failed\n")


@pytest.mark.e2e
def test_native_codegen_reports_the_standard_reason_from_main(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.files.io import IoError, IoReason
fn main() -> Result[None, IoError]:
    return Err(IoError { reason: IoReason.NotFound, message: 'missing' })
"""
    )
    result = build_and_run(native_codegen, tmp_path, files=True)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "io error [NotFound]: missing\n")


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("record", "pattern", "diagnostic"),
    [
        (
            "record Box[T]:\n    message: string\n    value: T",
            "Box { value: _ }",
            "The test for 'Box' needs its type arguments",
        ),
        ("record Other:\n    code: int32", "Other { code: _ }", "A value of protocol Error never holds Other"),
    ],
)
def test_native_codegen_reports_protocol_pattern_diagnostics(
    native_codegen: Path, tmp_path: Path, record: str, pattern: str, diagnostic: str
) -> None:
    source = f"""{record}
fn check(error: Error) -> int32:
    return match error:
        {pattern} => 1
        _ => 0
fn main():
    pass
"""
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "emit-object", output], input=source, text=True, capture_output=True, timeout=20
    )
    assert result.returncode == 2
    assert "E0322" in result.stdout and diagnostic in result.stdout
    assert not output.exists()
