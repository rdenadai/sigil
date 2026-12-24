"""Fiber stacks and context switches under the Task runtime."""

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import FIBER, MODES, RUNTIME, run_c

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# The rest of the runtime reports the failures of a fiber.
SOURCES = [FIBER, *sorted(RUNTIME.glob("*.c"))]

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

# docs/examples/04-expert/21-async-await.sl: optimized code keeps live registers and the
# floating-point rounding mode of each fiber across switches.
LIVE_REGISTERS = r"""
#define _DEFAULT_SOURCE
#include "fiber/fiber.h"
#include <assert.h>
#include <fenv.h>
#include <string.h>
#include <stdio.h>

static int switching;

__attribute__((noinline)) static uint64_t mix(uint64_t value) {
    return value * 6364136223846793005ULL + 1442695040888963407ULL;
}

static void work(void *argument) {
    uint64_t *out = argument;
    int mode = out[0] == 1 ? FE_UPWARD : FE_DOWNWARD;
    uint64_t r0 = out[0], r1 = r0 * 3, r2 = r0 * 5, r3 = r0 * 7, r4 = r0 * 11, r5 = r0 * 13;
    double d0 = (double)r0 * 0.5, d1 = d0 + 1, d2 = d0 + 2, d3 = d0 + 3, d4 = d0 + 4, d5 = d0 + 5;
    fesetround(mode);
    for (int step = 0; step < 1000; ++step) {
        r0 = mix(r0), r1 = mix(r1), r2 = mix(r2), r3 = mix(r3), r4 = mix(r4), r5 = mix(r5);
        d0 = d0 * 1.0000001 + d5 / 3, d1 += d0 / 7, d2 += d1 / 3, d3 += d2 / 7, d4 += d3 / 3, d5 = d4 * 1e-9;
        if (switching) sigil_fiber_suspend();
        assert(fegetround() == mode);
    }
    fesetround(FE_TONEAREST);
    double total = d0 + d1 + d2 + d3 + d4 + d5;
    out[1] = r0 ^ r1 ^ r2 ^ r3 ^ r4 ^ r5;
    memcpy(&out[2], &total, sizeof(total));
}

int main(void) {
    uint64_t expected_up[3] = {1}, expected_down[3] = {2}, up[3] = {1}, down[3] = {2};
    work(expected_up);
    work(expected_down);
    switching = 1;
    sigil_fiber *a = sigil_fiber_new(work, up), *b = sigil_fiber_new(work, down);
    while (!sigil_fiber_is_finished(a) || !sigil_fiber_is_finished(b)) {
        if (!sigil_fiber_is_finished(a)) sigil_fiber_resume(a);
        if (!sigil_fiber_is_finished(b)) sigil_fiber_resume(b);
        assert(fegetround() == FE_TONEAREST);
    }
    sigil_fiber_free(a);
    sigil_fiber_free(b);
    for (int index = 1; index < 3; ++index) assert(up[index] == expected_up[index] && down[index] == expected_down[index]);
    puts("ok");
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
    result = run_c(tmp_path, ROUND_TRIPS, SOURCES, asan=asan)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1 2 3 4 6 "


@pytest.mark.parametrize("asan", MODES)
def test_optimized_fibers_keep_registers_and_rounding_mode(tmp_path, asan: bool) -> None:
    result = run_c(tmp_path, LIVE_REGISTERS, SOURCES, asan=asan, optimize=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "ok\n"


@pytest.mark.parametrize("asan", MODES)
def test_fiber_runs_deep_recursion_and_nested_fibers(tmp_path, asan: bool) -> None:
    result = run_c(tmp_path, DEEP_AND_NESTED, SOURCES, asan=asan)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "4000 3\n"


@pytest.mark.parametrize("asan", MODES)
def test_many_fibers_interleave(tmp_path, asan: bool) -> None:
    result = run_c(tmp_path, MANY, SOURCES, asan=asan)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{5 * sum(range(2000))}\n"


def test_resuming_a_running_fiber_traps(tmp_path) -> None:
    result = run_c(tmp_path, SELF_RESUME, SOURCES, asan=False)
    assert result.returncode != 0
