"""The C runtime on several threads at once: each one has its own executor, loop, fibers and text buffers."""

import pytest

from tests.e2e.tasks.c_harness import EXECUTOR, FIBER, RUNTIME, UV_BACKEND, build_c, run_binary

SOURCE = """
#include "fiber/fiber.h"
#include "runtime_internal.h"
#include "tasks/tasks.h"

#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>

double sigil_parse_f64_value(const sigil_string *input, const char *file, uint64_t place);

enum { THREADS = 4, CHILDREN = 20 };

static void *child(void *env) {
    void *slept;
    for (int round = 0; round < 3; ++round) {
        sigil_task *sleep = sigil_task_sleep(1, NULL);
        uint8_t cancelled = sigil_task_await(sleep, &slept);
        sigil_task_release(sleep);
        if (cancelled) return NULL;
    }
    return env;
}

static void *root(void *env) {
    long total = 0;
    sigil_task *children[CHILDREN];
    for (long index = 0; index < CHILDREN; ++index) {
        children[index] = sigil_task_new(child, (void *)(index + 1), NULL, NULL);
        sigil_task_spawn(children[index]);
    }
    for (int index = 0; index < CHILDREN; ++index) {
        void *result;
        if (sigil_task_await(children[index], &result)) return NULL;
        total += (long)result;
        sigil_task_release(children[index]);
    }
    for (int index = 0; index < 200; ++index) {
        sigil_string *text = sigil_string_new((const uint8_t *)"12.5", 4, 4);
        if (sigil_parse_f64_value(text, NULL, 0) != 12.5) abort();
        sigil_string_release(text);
    }
    return (void *)(total * (long)env);
}

static void *runtime(void *argument) {
    sigil_task *task = sigil_task_new(root, argument, NULL, NULL);
    void *result = NULL;
    if (sigil_task_run_root(task, &result)) abort();
    sigil_task_release(task);
    sigil_fiber_thread_end();
    return result;
}

int main(void) {
    pthread_t threads[THREADS];
    long total = 0;
    for (long index = 0; index < THREADS; ++index) {
        if (pthread_create(&threads[index], NULL, runtime, (void *)(index + 1)) != 0) abort();
    }
    for (int index = 0; index < THREADS; ++index) {
        void *result;
        pthread_join(threads[index], &result);
        total += (long)result;
    }
    printf("%ld\\n", total);
    return 0;
}
"""


@pytest.mark.parametrize("mode", ["asan", "tsan"])
def test_each_thread_runs_its_own_executor(tmp_path, mode):
    sources = [FIBER, EXECUTOR, UV_BACKEND, *sorted(RUNTIME.glob("*.c"))]
    binary = build_c(tmp_path, SOURCE, sources, asan=mode == "asan", tsan=mode == "tsan", libuv=True)
    result = run_binary(binary)
    assert (result.returncode, result.stdout, result.stderr) == (0, f"{210 * 10}\n", "")
