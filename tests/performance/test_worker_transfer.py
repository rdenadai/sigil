"""A value that nothing else refers to goes to another worker in constant time.

Coverage program: docs/examples/04-expert/21f-workers.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import RUNTIME, build_c, run_binary
from tests.e2e.workers.test_transfer import PRELUDE

pytestmark = [pytest.mark.e2e, pytest.mark.performance, E2E_SKIP]

UNUSED = """#define _POSIX_C_SOURCE 200809L
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wunused-const-variable"
"""
MAIN = """
#include <time.h>

static double now(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (double)time.tv_sec + (double)time.tv_nsec / 1e9;
}

int main(void) {
    size_t count = 8388608;
    int64_t *values = malloc(count * sizeof(*values));
    memset(values, 1, count * sizeof(*values));
    sigil_list *list = sigil_list_new(&integers, values, count);
    free(values);
    sigil_list *slot = list;
    double started = now();
    sigil_transfer(&message_integers, &slot);
    double moved = now() - started;
    CHECK(slot == list);
    sigil_list_retain(list);
    started = now();
    sigil_transfer(&message_integers, &slot);
    double copied = now() - started;
    CHECK(slot != list && slot->length == count);
    sigil_message_release(&message_integers, &slot);
    sigil_list_release(list);
    printf("%.9f %.9f", moved, copied);
    return 0;
}
"""


def test_a_move_does_not_depend_on_the_size(tmp_path: Path) -> None:
    sources = [RUNTIME / "workers/transfer.c", *sorted(RUNTIME.glob("*.c"))]
    result = run_binary(build_c(tmp_path, UNUSED + PRELUDE + MAIN, sources))
    assert result.returncode == 0, result.stdout + result.stderr
    moved, copied = map(float, result.stdout.split())
    assert moved < 0.001
    assert copied > 50 * moved
