"""`io.read_line` when input arrives while a reader is being cancelled or started.

The windows are a few instructions wide, so the harness includes io.c and makes
the input arrive inside them. Coverage program: docs/examples/04-expert/21-async-await.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import EXECUTOR, FIBER, MODES, RUNTIME, UV_BACKEND, build_c, run_binary
from tests.e2e.tasks.tasks_c import PRELUDE

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SCENARIOS = r"""
#include <uv.h>

static void loop_thread_lock(uv_mutex_t *lock);
#undef _DEFAULT_SOURCE
#define uv_mutex_lock(lock) loop_thread_lock(lock)
#include "std/files/io.c"
#undef uv_mutex_lock

static int input_writer;
static int locks_until_input;

static void write_input(const char *bytes) {
    assert(write(input_writer, bytes, strlen(bytes)) == (ssize_t)strlen(bytes));
    for (;;) {
        uv_mutex_lock(&input.lock);
        int arrived = input.state == ARRIVED;
        uv_mutex_unlock(&input.lock);
        if (arrived) return;
        usleep(1000);
    }
}

static void loop_thread_lock(uv_mutex_t *lock) {
    /* The reader thread takes the lock too, but never while the count is set: its read is blocked. */
    if (locks_until_input > 0 && --locks_until_input == 0) write_input("one\ntwo\n");
    uv_mutex_lock(lock);
}

static uint8_t read_one(void) {
    sigil_task *line = sigil_io_read_line();
    void *result;
    uint8_t cancelled = sigil_task_await(line, &result);
    if (!cancelled) {
        sigil_string *text = ((line_result *)result)->line.text;
        char copy[16] = {0};
        memcpy(copy, sigil_string_bytes(text), sigil_string_byte_length(text));
        note(copy);
    }
    sigil_task_release(line);
    return cancelled;
}

static void pause_ms(uint64_t milliseconds) {
    sigil_task *sleep = sigil_task_sleep(milliseconds, NULL);
    void *result;
    assert(sigil_task_await(sleep, &result) == 0);
    sigil_task_release(sleep);
}

static void *reader(void *env) {
    (void)env;
    if (read_one()) note("unwound");
    return NULL;
}

/* Joins a spawned read, as a `handle` does. */
static void *joining_reader(void *env) {
    (void)env;
    sigil_task_scope *scope = sigil_task_scope_open();
    sigil_task *line = sigil_io_read_line();
    sigil_task_spawn(line);
    sigil_task_release(line);
    if (sigil_task_scope_close(scope, 0)) note("unwound");
    return NULL;
}

static void *cancel_after_input(sigil_task_body body) {
    sigil_task *first = sigil_task_new(body, NULL, NULL, NULL);
    sigil_task_spawn(first);
    pause_ms(20);
    /* The loop has not run since the line arrived, so the reader is cancelled before its delivery. */
    write_input("one\ntwo\n");
    sigil_task_cancel(first);
    sigil_task_release(first);
    assert(read_one() == 0 && read_one() == 0);
    return NULL;
}

static void *awaiting_main(void *env) {
    (void)env;
    return cancel_after_input(reader);
}

static void *joining_main(void *env) {
    (void)env;
    return cancel_after_input(joining_reader);
}

static void *starting_main(void *env) {
    (void)env;
    sigil_task *first = sigil_io_read_line();
    sigil_task_spawn(first);
    pause_ms(20);
    sigil_task_cancel(first);
    sigil_task_release(first);
    /* The abandoned read returns after the next reader looked for it and before it asks to be woken. */
    locks_until_input = 2;
    assert(read_one() == 0 && read_one() == 0);
    return NULL;
}

int main(int argc, char **argv) {
    (void)argc;
    int ends[2];
    assert(pipe(ends) == 0 && dup2(ends[0], STDIN_FILENO) == STDIN_FILENO);
    input_writer = ends[1];
    alarm(20);
    if (strcmp(argv[1], "awaiting") == 0) return run_main(awaiting_main);
    if (strcmp(argv[1], "joining") == 0) return run_main(joining_main);
    return run_main(starting_main);
}
"""


@pytest.fixture(scope="module", params=MODES)
def binary(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("read-line")
    # io.c shares the errors and the copying of files with std.files.fs.
    sources = [
        FIBER,
        EXECUTOR,
        UV_BACKEND,
        RUNTIME / "std/files/fs.c",
        RUNTIME / "std/files/files.c",
        *sorted(RUNTIME.glob("*.c")),
    ]
    return build_c(directory, PRELUDE + SCENARIOS, sources, asan=request.param, libuv=True)


@pytest.mark.parametrize(
    ("scenario", "trace"),
    [("awaiting", "unwound one two "), ("joining", "unwound one two "), ("starting", "one two ")],
)
def test_input_that_arrives_around_a_cancel_reaches_the_next_reader(binary: Path, scenario: str, trace: str) -> None:
    result = run_binary(binary, scenario)
    assert (result.returncode, result.stdout) == (0, f"{trace}| done -1 env=0 results=0\n"), result.stderr
