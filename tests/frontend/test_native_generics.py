"""Exercise concrete instances of generic Sigil functions in the native backend."""

from pathlib import Path

import pytest

from src.frontend.process import NativeFrontend
from src.module_graph import STD_MODULE_ROOT
from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_lowers_generic_calls_with_defaults_and_recursion(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "values.sl").write_text(
        """module values

export fn repeat[T](value: T, count: int64, fallback: T = value) -> T:
    if count <= 0:
        return fallback
    return repeat[T](value, count - 1, fallback)

export fn optional[T](value: T) -> Option[T]:
    return value
"""
    )
    (tmp_path / "main.sl").write_text(
        """from values import repeat
import values as v

enum Mode:
    Read
    Write

fn wrap[T](value: T) -> Option[T]:
    let captured: T = value
    return v.optional[T](captured)

fn describe[T](value: T) -> string:
    return `value={value}`

fn main():
    print(repeat(42, 2))
    print(repeat('hello', 3, fallback='world'))
    print(repeat[Mode](Mode.Read, 1, Mode.Write))
    print(wrap(21) ?? 0)
    print(wrap('sigil') ?? 'missing')
    print(describe(Mode.Read))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\nworld\nWrite\n21\nsigil\nvalue=Read\n", "")


@pytest.mark.e2e
def test_native_codegen_lowers_async_generic_calls(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """async fn identity[T](value: T) -> T:
    return value

async fn main():
    let text = await identity(`async-{42}`)
    let count = await identity(7)
    print(text)
    print(count)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "async-42\n7\n", "")


def test_native_analyzer_resolves_document_reflection_and_generic_templates(native_frontend: None) -> None:
    frontend = NativeFrontend.configured()
    assert frontend is not None
    prelude = (STD_MODULE_ROOT / "language/core.sl").read_bytes().hex()
    encoding = (STD_MODULE_ROOT / "formats/encoding.sl").read_bytes().hex()
    document = (STD_MODULE_ROOT / "formats/document.sl").read_bytes().hex()
    packet = f"sigil-native-analysis/1\n{prelude}\nstd.formats.encoding\t{encoding}\nstd.formats.document\t{document}"
    reply = frontend.run("semantic-wire", ["-"], packet.encode(), "<stdlib>")
    assert (reply.returncode, reply.stderr) == (0, b"")
    assert b"MODULE\tstd.formats.document\n" in reply.stdout
    assert b"UNSUPPORTED\t" not in reply.stdout
    assert b"SEMANTIC\t" not in reply.stdout
    assert f"INTRINSIC\t{'variant_at'.encode().hex()}\t".encode() in reply.stdout
