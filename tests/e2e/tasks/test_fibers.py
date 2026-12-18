"""Fiber stacks and context switches under the Task runtime."""

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import FIBER, MODES, run_c

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/21-async-await.sl: Tasks run on these fibers.
ROUND_TRIPS = r"""
#include "fiber/fiber.h"
#include <assert.h>
#include <stdio.h>

static int trace[8], count;

static void entry(void *argument) {
    assert(sigil_fiber_current() != NULL);
    double scaled = *(int *)argument * 1.5;
    trace[count++] = 1;
    sigil_fiber_suspend();
    trace[count++] = 3;
    sigil_fiber_suspend();
    trace[count++] = (int)(scaled * 2);
}

int main(void) {
    int value = 2;
    sigil_fiber *fiber = sigil_fiber_new(entry, &value);
    assert(sigil_fiber_current() == NULL);
    sigil_fiber_resume(fiber);
    trace[count++] = 2;
    sigil_fiber_resume(fiber);
    trace[count++] = 4;
    assert(!sigil_fiber_is_finished(fiber));
    sigil_fiber_resume(fiber);
    assert(sigil_fiber_is_finished(fiber) && sigil_fiber_current() == NULL);
    sigil_fiber_free(fiber);
    sigil_fiber_free(sigil_fiber_new(entry, &value)); /* never started */
    for (int index = 0; index < count; ++index) printf("%d ", trace[index]);
    return 0;
}
"""

# docs/examples/04-expert/21-async-await.sl: deep recursion and fibers resuming fibers.
DEEP_AND_NESTED = r"""
#include "fiber/fiber.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static volatile int sink;

static int recurse(int depth) {
    char buffer[64];
    memset(buffer, depth & 0xff, sizeof(buffer));
    sink = buffer[depth % 64];
    return depth == 0 ? 0 : 1 + recurse(depth - 1);
}

static void deep(void *argument) {
    int result = recurse(*(int *)argument);
    sigil_fiber_suspend();
    *(int *)argument = result;
}

static void inner(void *argument) {
    for (int step = 0; step < 3; ++step) {
        ++*(int *)argument;
        sigil_fiber_suspend();
    }
}

static void outer(void *argument) {
    int pulled = 0;
    sigil_fiber *child = sigil_fiber_new(inner, &pulled);
    while (!sigil_fiber_is_finished(child)) {
        sigil_fiber_resume(child);
        sigil_fiber_suspend(); /* back to the thread, child stays suspended */
    }
    sigil_fiber_free(child);
    *(int *)argument = pulled;
}

int main(void) {
    int depth = 4000;
    sigil_fiber *fiber = sigil_fiber_new(deep, &depth);
    sigil_fiber_resume(fiber);
    sigil_fiber_resume(fiber);
    assert(sigil_fiber_is_finished(fiber) && depth == 4000);
    sigil_fiber_free(fiber);

    int pulled = 0;
    fiber = sigil_fiber_new(outer, &pulled);
    while (!sigil_fiber_is_finished(fiber)) sigil_fiber_resume(fiber);
    sigil_fiber_free(fiber);
    printf("%d %d\n", depth, pulled);
    return 0;
}
"""

# docs/examples/04-expert/21-async-await.sl: many live fibers interleave.
MANY = r"""
#include "fiber/fiber.h"
#include <assert.h>
#include <stdio.h>

enum { FIBERS = 2000, STEPS = 5 };
static long total;

static void entry(void *argument) {
    long id = (long)(*(int *)argument);
    for (int step = 0; step < STEPS; ++step) {
        total += id;
        sigil_fiber_suspend();
    }
}

int main(void) {
    static sigil_fiber *fibers[FIBERS];
    static int ids[FIBERS];
    for (int index = 0; index < FIBERS; ++index) {
        ids[index] = index;
        fibers[index] = sigil_fiber_new(entry, &ids[index]);
    }
    for (int round = 0; round <= STEPS; ++round) {
        for (int index = 0; index < FIBERS; ++index) sigil_fiber_resume(fibers[index]);
    }
    for (int index = 0; index < FIBERS; ++index) {
        assert(sigil_fiber_is_finished(fibers[index]));
        sigil_fiber_free(fibers[index]);
    }
    printf("%ld\n", total);
    return 0;
}
"""

# docs/examples/04-expert/21-async-await.sl: a fiber cannot resume itself or its resumer.
SELF_RESUME = r"""
#include "fiber/fiber.h"

static sigil_fiber *fiber;

static void entry(void *argument) {
    (void)argument;
    sigil_fiber_resume(fiber);
}

int main(void) {
    fiber = sigil_fiber_new(entry, NULL);
    sigil_fiber_resume(fiber);
    return 0;
}
"""


@pytest.mark.parametrize("asan", MODES)
def test_fiber_round_trips_keep_locals_and_order(tmp_path, asan: bool) -> None:
    result = run_c(tmp_path, ROUND_TRIPS, [FIBER], asan=asan)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1 2 3 4 6 "


@pytest.mark.parametrize("asan", MODES)
def test_fiber_runs_deep_recursion_and_nested_fibers(tmp_path, asan: bool) -> None:
    result = run_c(tmp_path, DEEP_AND_NESTED, [FIBER], asan=asan)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "4000 3\n"


@pytest.mark.parametrize("asan", MODES)
def test_many_fibers_interleave(tmp_path, asan: bool) -> None:
    result = run_c(tmp_path, MANY, [FIBER], asan=asan)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{5 * sum(range(2000))}\n"


def test_resuming_a_running_fiber_traps(tmp_path) -> None:
    result = run_c(tmp_path, SELF_RESUME, [FIBER], asan=False)
    assert result.returncode != 0
