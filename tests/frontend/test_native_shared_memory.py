"""Check native code generation against the shared-memory runtime ABI."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_shared_memory_preserves_handles_and_payloads(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.system.shared as shared

fn main() -> Result[None, shared.SharedError]:
    let buffer = try shared.allocate(32)
    print(shared.size(buffer))
    shared.set_u8(buffer, 0, byte(255))
    shared.set_f64(buffer, 8, 1.25)
    shared.atomic_store_i32(buffer, 16, -2)
    shared.atomic_store_i64(buffer, 24, 5)
    print(int32(shared.get_u8(buffer, 0)))
    print(shared.get_f64(buffer, 8))
    print(shared.compare_exchange_i32(buffer, 16, -2, 4))
    print(shared.get_i32(buffer, 16))
    print(shared.atomic_add_i64(buffer, 24, 3))
    print(shared.atomic_load_i64(buffer, 24))
    shared.write_bytes(buffer, 0, [byte(65), byte(66)])
    let bytes = shared.read_bytes(buffer, 0, 2)
    print(int32(bytes.get(0)))
    print(int32(bytes.get(1)))
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(shared_memory=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "32\n255\n1.25\n-2\n4\n5\n8\n65\n66\n",
        "",
    )
