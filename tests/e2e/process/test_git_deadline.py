"""Native Git process deadlines for docs/examples/02-intermediate/21-packages/main.sl."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROBE = """
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <sys/wait.h>
#include <time.h>

int32_t sigilc_publish_test(char *, char *, char *);
int32_t sigilc_git_run(char *, int64_t, int64_t, const char *, const char *);

static int reads, failure;

int __wrap_clock_gettime(clockid_t clock, struct timespec *time) {
    assert(clock == CLOCK_MONOTONIC);
    if (++reads == failure) {
        errno = EIO;
        return -1;
    }
    *time = (struct timespec){.tv_sec = failure ? 600 * reads : 0};
    return 0;
}

int main(void) {
    assert(sigilc_git_run("0", 1, 2, "", "out") == 0);
    assert(sigilc_publish_test("./runner", "work", "normal") == 19);
    for (failure = 1; failure <= 3; ++failure) {
        reads = 0;
        int status = sigilc_git_run("1", 1, 2, "", "out");
        assert(status == (failure == 3 ? -ETIMEDOUT : -EIO));
        assert(waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
        reads = 0;
        assert(sigilc_publish_test("./runner", "work", "slow") == status);
        assert(waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD);
    }
}
"""


@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("cc"), reason="Linux native Git driver")
def test_git_reaps_child_on_clock_failure_or_timeout(tmp_path: Path) -> None:
    runtime = Path(__file__).resolve().parents[3] / "src/runtime/std/system/process.c"
    git = tmp_path / "git"
    git.write_text("#!/bin/sh\nexec /bin/sleep $1\n")
    git.chmod(0o700)
    runner = tmp_path / "runner"
    runner.write_text(
        '#!/bin/sh\n[ "$4" = slow ] && exec /bin/sleep 1\n'
        '[ "$1" = test ] && [ "$2" = --build-dir ] && [ "$3" = work ] || exit 1\n'
        '[ -z "$GIT_DIR" ] && [ "$GIT_TERMINAL_PROMPT" = 0 ] || exit 2\nexit 19\n'
    )
    runner.chmod(0o700)
    subprocess.run(
        [
            "cc",
            "-ffunction-sections",
            "-Wl,--gc-sections",
            "-Wl,--wrap=clock_gettime",
            str(runtime),
            "-x",
            "c",
            "-",
            "-o",
            "probe",
        ],
        input=PROBE,
        text=True,
        cwd=tmp_path,
        check=True,
    )
    subprocess.run(
        ["./probe"], cwd=tmp_path, env={**os.environ, "PATH": str(tmp_path), "GIT_DIR": "outer"}, timeout=5, check=True
    )
