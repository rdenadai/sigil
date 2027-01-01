"""HTTP dates use civil time, including when the system clock moves backwards."""

from __future__ import annotations

import http.client
import subprocess
import sys
from email.utils import formatdate
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_http.server_process import build, running

pytestmark = [pytest.mark.e2e, E2E_SKIP, pytest.mark.skipif(sys.platform != "linux", reason="requires LD_PRELOAD")]

CLOCK = """#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

int clock_gettime(clockid_t clock, struct timespec *now) {
    const char *filename = getenv("SIGIL_TEST_CLOCK_FILE");
    if (clock == CLOCK_REALTIME && filename != NULL) {
        FILE *data = fopen(filename, "r");
        if (data != NULL) {
            long long seconds;
            int read = fscanf(data, "%lld", &seconds);
            fclose(data);
            if (read == 1) {
                now->tv_sec = (time_t)seconds;
                now->tv_nsec = 0;
                return 0;
            }
        }
    }
    return (int)syscall(SYS_clock_gettime, clock, now);
}
"""


@pytest.mark.parametrize("synchronous", [False, True], ids=["async", "sync"])
def test_automatic_date_follows_wall_clock_and_keeps_explicit_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, synchronous: bool
) -> None:
    module = "http_sync" if synchronous else "http"
    modifier = "" if synchronous else "async "
    wait = "" if synchronous else "await "
    source = f"""import std.system.env as env
import std.network.{module} as http

{modifier}fn answer(request: http.Request) -> Result[http.Response, Error]:
    if request.path() == '/custom':
        return Ok(http.text('same body', headers={{'Date': 'Thu, 01 Jan 1970 00:00:00 GMT'}}))
    return Ok(http.text('same body'))

{modifier}fn main() -> Result[None, Error]:
    try {wait}http.serve(answer, port=int32(env.args().get(0)))
    return Ok(None)
"""
    binary = build(tmp_path, source, asan=False)
    clock_source = tmp_path / "clock.c"
    clock_source.write_text(CLOCK)
    library = tmp_path / "clock.so"
    subprocess.run(["cc", "-shared", "-fPIC", clock_source, "-o", library], check=True, timeout=30)
    clock = tmp_path / "second"
    next_clock = tmp_path / "next-second"
    clock.write_text("1700000000\n")
    monkeypatch.setenv("LD_PRELOAD", str(library))
    monkeypatch.setenv("SIGIL_TEST_CLOCK_FILE", str(clock))

    with running(binary) as server:
        client = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
        try:
            for second, target, expected in (
                (1700000000, "/", formatdate(1700000000, usegmt=True)),
                (1700000000, "/", formatdate(1700000000, usegmt=True)),
                (1700000001, "/", formatdate(1700000001, usegmt=True)),
                (1700000002, "/custom", formatdate(0, usegmt=True)),
                (1699999999, "/", formatdate(1699999999, usegmt=True)),
            ):
                next_clock.write_text(f"{second}\n")
                next_clock.replace(clock)
                client.request("GET", target)
                response = client.getresponse()
                assert (response.status, response.getheader("date"), response.read()) == (200, expected, b"same body")
        finally:
            client.close()
