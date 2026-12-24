"""Timer sleeps through the libuv wait backend."""

import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import EXECUTOR, FIBER, MODES, RUNTIME, UV_BACKEND, build_c, run_binary
from tests.e2e.tasks.tasks_c import PRELUDE

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/21-async-await.sl: sleeps park Tasks on libuv timers.
SCENARIOS = r"""
#include <time.h>

static double now_ms(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec * 1000.0 + now.tv_nsec / 1e6;
}

static void *sleeper(void *env) {
    job *self = env;
    char text[64];
    sigil_task *sleep = sigil_task_sleep((uint64_t)self->value, NULL);
    void *result;
    uint8_t cancelled = sigil_task_await(sleep, &result);
    sigil_task_release(sleep);
    snprintf(text, sizeof(text), cancelled ? "%s-unwound" : "%s", self->name);
    note(text);
    return NULL;
}

static void *overlap_main(void *env) {
    (void)env;
    static job slow_job = {"slow", 120}, fast_job = {"fast", 30};
    double started = now_ms();
    sigil_task *slow_task = task(sleeper, &slow_job), *fast_task = task(sleeper, &fast_job);
    sigil_task_spawn(slow_task);
    sigil_task_spawn(fast_task);
    void *result;
    assert(sigil_task_await(slow_task, &result) == 0 && sigil_task_await(fast_task, &result) == 0);
    double elapsed = now_ms() - started;
    /* Both timers run at once; the bound is generous for loaded CI runners. */
    assert(elapsed >= 115 && elapsed < 1000);
    sigil_task_release(slow_task);
    sigil_task_release(fast_task);
    return NULL;
}

static void *cancel_main(void *env) {
    (void)env;
    static job long_job = {"long", 10000};
    double started = now_ms();
    sigil_task *waiting = task(sleeper, &long_job);
    sigil_task_spawn(waiting);
    assert(yield_now() == 0);
    sigil_task_cancel(waiting);
    /* Cancelling a native sleep directly stops its timer as well. */
    sigil_task *sleep = sigil_task_sleep(10000, NULL);
    sigil_task_spawn(sleep);
    assert(yield_now() == 0 && sigil_task_status(sleep) == SIGIL_TASK_WAITING);
    sigil_task_cancel(sleep);
    assert(sigil_task_status(sleep) == SIGIL_TASK_CANCELLED);
    sigil_task_release(sleep);
    while (sigil_task_status(waiting) != SIGIL_TASK_CANCELLED) assert(yield_now() == 0);
    sigil_task_release(waiting);
    assert(now_ms() - started < 1000);
    return NULL;
}

static int woke;

static void *zero_sleeper(void *env) {
    (void)env;
    sigil_task *sleep = sigil_task_sleep(0, NULL);
    void *result;
    assert(sigil_task_await(sleep, &result) == 0);
    sigil_task_release(sleep);
    woke = 1;
    return NULL;
}

static void *zero_main(void *env) {
    (void)env;
    sigil_task *sleeping = sigil_task_new(zero_sleeper, NULL, NULL, NULL);
    sigil_task_spawn(sleeping);
    /* A busy ready queue must not starve the timer backend. */
    int turns = 0;
    while (!woke) {
        assert(yield_now() == 0);
        ++turns;
    }
    sigil_task_release(sleeping);
    return boxed(turns > 0);
}

static void *busy_main(void *env) {
    (void)env;
    sigil_task *sleep = sigil_task_sleep(1, NULL);
    void *result;
    assert(sigil_task_await(sleep, &result) == 0);
    sigil_task_release(sleep);
    /* CPU work between sleeps leaves the loop clock stale. */
    double busy = now_ms();
    while (now_ms() - busy < 200) {
    }
    double started = now_ms();
    sleep = sigil_task_sleep(50, NULL);
    assert(sigil_task_await(sleep, &result) == 0);
    sigil_task_release(sleep);
    return boxed(now_ms() - started >= 45);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    if (strcmp(argv[1], "overlap") == 0) return run_main(overlap_main);
    if (strcmp(argv[1], "cancel") == 0) {
        double started = now_ms();
        int status = run_main(cancel_main);
        /* The sleep that only the cancelled sleeper awaited must not hold the executor. */
        assert(now_ms() - started < 5000);
        return status;
    }
    if (strcmp(argv[1], "busy") == 0) return run_main(busy_main);
    if (strcmp(argv[1], "zero") == 0) {
        run_main(zero_main);
        woke = 0;
        trace[0] = '\0';
        return run_main(zero_main); /* the loop shuts down and starts again */
    }
    return 2;
}
"""


@pytest.fixture(scope="module", params=MODES)
def sleep_binary(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("sleep")
    return build_c(
        directory,
        PRELUDE + SCENARIOS,
        [FIBER, EXECUTOR, UV_BACKEND, *sorted(RUNTIME.glob("*.c"))],
        asan=request.param,
        libuv=True,
    )


def test_sleeps_overlap_on_one_loop(sleep_binary: Path) -> None:
    result = run_binary(sleep_binary, "overlap")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "fast slow | done -1 env=2 results=0\n"


def test_cancel_stops_pending_timers(sleep_binary: Path) -> None:
    result = run_binary(sleep_binary, "cancel")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "long-unwound | done -1 env=1 results=0\n"


def test_the_event_loop_survives_closed_standard_descriptors(sleep_binary: Path) -> None:
    result = subprocess.run(["sh", "-c", 'exec "$0" zero <&- >&- 2>&-', sleep_binary], timeout=30, check=False)
    assert result.returncode == 0


def test_zero_sleep_wakes_on_the_next_loop_turn(sleep_binary: Path) -> None:
    result = run_binary(sleep_binary, "zero")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "| done 1 env=0 results=1\n| done 1 env=0 results=2\n"


def test_sleep_after_cpu_work_waits_its_full_duration(sleep_binary: Path) -> None:
    result = run_binary(sleep_binary, "busy")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "| done 1 env=0 results=1\n"
