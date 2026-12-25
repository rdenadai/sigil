"""Measure a transfer through `std.network.net` separately from the cost of compiling.

Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program
from tests.e2e.net.servers import DOUBLED, IMPORTS, MAIN, echo, serve
from tests.performance.processor_time import cpu_seconds

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]


def test_an_echoed_transfer_costs_a_copy_per_byte(tmp_path: Path) -> None:
    source = tmp_path / "transfer.sl"
    with serve(echo) as server:
        source.write_text(
            IMPORTS + DOUBLED + "async fn send(s: TcpStream) -> Result[None, NetError]:\n"
            "    let block = doubled('0123456789abcdef', 16)\n"
            "    for i in 0..64:\n        try await net.write(s, block)\n"
            "    return Ok(None)\n\n" + MAIN.replace("PORT", str(server.port)) + "    let sending = spawn(send(s))\n"
            "    let total: int64 = 0\n"
            "    loop total < 67108864:\n"
            "        let data = try await net.read(s, 65536)\n"
            "        if data is list[byte]:\n            total += int64(len(data))\n"
            "        else:\n            break\n"
            "    try await sending\n"
            "    print(total)\n"
            "    return await net.close(s)\n"
        )
        build_dir = tmp_path / "build"
        compilation = compile_program(source, build_dir)
        assert compilation.returncode == 0, compilation.stderr

        started = cpu_seconds()
        result = subprocess.run([str(build_dir / "transfer")], capture_output=True, text=True, check=False, timeout=60)
        elapsed = cpu_seconds() - started

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{2**26}\n"
    # 64 MiB each way. The bound only catches a cost per byte or per chunk that grows out of hand.
    assert elapsed < 10.0, f"the 64 MiB echo took {elapsed:.2f}s"
    print(f"64 MiB echo: {elapsed:.2f}s")
