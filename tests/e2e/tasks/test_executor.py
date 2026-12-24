"""Task scheduling, cancellation, join scopes and deadlock detection in the C executor."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.tasks.c_harness import EXECUTOR, FIBER, MODES, RUNTIME, build_c, run_binary
from tests.e2e.tasks.tasks_c import PRELUDE

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/21-async-await.sl: each scenario is one async main.
SCENARIOS = r"""
static sigil_task *shared;

static void *await_shared(void *env) {
    job *self = env;
    char text[64];
    void *result;
    if (sigil_task_await(shared, &result)) {
        snprintf(text, sizeof(text), "%s-cancelled", self->name);
    } else {
        snprintf(text, sizeof(text), "%s=%d", self->name, *(int *)result);
    }
    note(text);
    return NULL;
}

static void *order_main(void *env) {
    (void)env;
    static job a = {"A", 1}, b = {"B", 2}, c = {"C", 42}, cold = {"cold", 0};
    sigil_task *ta = task(named, &a), *tb = task(named, &b), *tc = task(named, &c), *tcold = task(named, &cold);
    sigil_task_spawn(ta);
    sigil_task_spawn(tb);
    sigil_task_spawn(ta);
    note("main");
    void *result;
    assert(sigil_task_await(tc, &result) == 0 && *(int *)result == 42);
    assert(sigil_task_status(ta) == SIGIL_TASK_DONE && sigil_task_status(tcold) == SIGIL_TASK_COLD);
    assert(sigil_task_await(ta, &result) == 0 && *(int *)result == 1);
    sigil_task_release(ta);
    sigil_task_release(tb);
    sigil_task_release(tc);
    sigil_task_release(tcold);
    return boxed(7);
}

static void *shared_main(void *env) {
    (void)env;
    static job target = {"T", 1}, first = {"w1", 0}, second = {"w2", 0};
    shared = task(slow, &target);
    sigil_task *a = task(await_shared, &first), *b = task(await_shared, &second);
    sigil_task_spawn(a);
    sigil_task_spawn(b);
    void *result;
    assert(sigil_task_await(a, &result) == 0 && sigil_task_await(b, &result) == 0);
    sigil_task_release(a);
    sigil_task_release(b);
    sigil_task_release(shared);
    return NULL;
}

static sigil_task *self_cancelling;

static void *cancel_self_then_finish(void *env) {
    (void)env;
    sigil_task_cancel(self_cancelling);
    note("S");
    return boxed(3);
}

static void *cancel_main(void *env) {
    (void)env;
    void *result;
    /* A cold Task is cancelled at once, and awaiting it cancels the awaiter. */
    static job never = {"never", 0}, probe = {"probe", 0};
    shared = task(named, &never);
    sigil_task_cancel(shared);
    sigil_task_cancel(shared);
    assert(sigil_task_status(shared) == SIGIL_TASK_CANCELLED);
    sigil_task *awaiter = task(await_shared, &probe);
    sigil_task_spawn(awaiter);
    while (sigil_task_status(awaiter) != SIGIL_TASK_CANCELLED) assert(yield_now() == 0);
    sigil_task_release(awaiter);
    sigil_task_release(shared);

    /* Cancelling one awaiter leaves the shared target running. */
    static job target = {"X", 3}, waiter = {"W", 0};
    shared = task(slow, &target);
    sigil_task_spawn(shared);
    awaiter = task(await_shared, &waiter);
    sigil_task_spawn(awaiter);
    assert(yield_now() == 0);
    sigil_task_cancel(awaiter);
    assert(sigil_task_await(shared, &result) == 0 && *(int *)result == 3);
    assert(sigil_task_status(awaiter) == SIGIL_TASK_CANCELLED);
    /* Cancel after completion is a no-op and keeps the result. */
    sigil_task_cancel(shared);
    assert(sigil_task_await(shared, &result) == 0 && *(int *)result == 3);
    sigil_task_release(awaiter);
    sigil_task_release(shared);

    /* A Task that completes before reaching a suspension point keeps its result. */
    self_cancelling = sigil_task_new(cancel_self_then_finish, NULL, NULL, release_result);
    assert(sigil_task_await(self_cancelling, &result) == 0 && *(int *)result == 3);
    sigil_task_release(self_cancelling);

    /* A Task cancelled before it first runs never runs. */
    static job ready = {"R", 0};
    sigil_task *queued = task(named, &ready);
    sigil_task_spawn(queued);
    sigil_task_cancel(queued);
    assert(yield_now() == 0 && sigil_task_status(queued) == SIGIL_TASK_CANCELLED);
    sigil_task_release(queued);

    /* Cancelling an awaited Task cancels every awaiter. */
    static job doomed = {"D", 5}, one = {"d1", 0}, two = {"d2", 0};
    shared = task(slow, &doomed);
    sigil_task *a = task(await_shared, &one), *b = task(await_shared, &two);
    sigil_task_spawn(a);
    sigil_task_spawn(b);
    assert(yield_now() == 0 && yield_now() == 0);
    sigil_task_cancel(shared);
    while (sigil_task_status(b) != SIGIL_TASK_CANCELLED) assert(yield_now() == 0);
    assert(sigil_task_status(a) == SIGIL_TASK_CANCELLED);
    sigil_task_release(a);
    sigil_task_release(b);
    sigil_task_release(shared);
    return NULL;
}

static void *spawn_grandchild(void *env) {
    job *self = env;
    static job grandchild = {"g", 2};
    sigil_task *child = task(slow, &grandchild);
    sigil_task_spawn(child);
    sigil_task_release(child);
    note(self->name);
    return NULL;
}

static void *join_slow_child(void *env) {
    (void)env;
    static job child = {"K", 100};
    sigil_task_scope *scope = sigil_task_scope_open();
    sigil_task *k = task(slow, &child);
    sigil_task_spawn(k);
    sigil_task_release(k);
    if (sigil_task_scope_close(scope, 0)) {
        note("J-unwound");
        return NULL;
    }
    note("J");
    return NULL;
}

static void *scope_main(void *env) {
    (void)env;
    static job first = {"c1", 3}, second = {"c2", 0}, third = {"c3", 100};
    sigil_task_scope *scope = sigil_task_scope_open();
    sigil_task *c1 = task(slow, &first), *c2 = task(spawn_grandchild, &second);
    sigil_task_spawn(c1);
    sigil_task_spawn(c2);
    sigil_task_release(c1);
    sigil_task_release(c2);
    note("closing");
    assert(sigil_task_scope_close(scope, 0) == 0);
    note("closed");

    scope = sigil_task_scope_open();
    sigil_task *c3 = task(slow, &third);
    sigil_task_spawn(c3);
    assert(yield_now() == 0);
    assert(sigil_task_scope_close(scope, 1) == 0);
    assert(sigil_task_status(c3) == SIGIL_TASK_CANCELLED);
    sigil_task_release(c3);

    /* Cancelling a Task while it joins cancels its scope's children first. */
    sigil_task *joiner = sigil_task_new(join_slow_child, NULL, NULL, release_result);
    sigil_task_spawn(joiner);
    assert(yield_now() == 0 && yield_now() == 0);
    sigil_task_cancel(joiner);
    while (sigil_task_status(joiner) != SIGIL_TASK_CANCELLED) assert(yield_now() == 0);
    sigil_task_release(joiner);
    return NULL;
}

/* Runs until cancelled, then spawns more work while unwinding (spawn in finally is allowed). */
static void *unwind_then_spawn(void *env) {
    job *self = env;
    static job late = {"late", 0};
    while (!yield_now()) {
    }
    note(self->name);
    sigil_task *more = task(named, &late);
    sigil_task_spawn(more);
    sigil_task_release(more);
    return NULL;
}

static void *late_spawn_main(void *env) {
    (void)env;
    static job member = {"m-unwound", 0};
    sigil_task_scope *scope = sigil_task_scope_open();
    sigil_task *m = task(unwind_then_spawn, &member);
    sigil_task_spawn(m);
    sigil_task_release(m);
    assert(yield_now() == 0);
    assert(sigil_task_scope_close(scope, 1) == 0);
    note("closed");
    return NULL;
}

static void *late_spawn_cancelled_main(void *env) {
    (void)env;
    static job member = {"root-unwound", 0}, never = {"never", 0};
    sigil_task *m = task(unwind_then_spawn, &member);
    sigil_task_spawn(m);
    sigil_task_release(m);
    assert(yield_now() == 0);
    sigil_task *gone = task(named, &never);
    sigil_task_cancel(gone);
    void *result;
    assert(sigil_task_await(gone, &result) == 1);
    sigil_task_release(gone);
    return NULL;
}

static sigil_task *borrowed;

static void *await_borrowed(void *env) {
    (void)env;
    void *result;
    note(sigil_task_await(borrowed, &result) == 0 ? "borrowed-ok" : "borrowed-cancelled");
    return NULL;
}

static void *borrowed_main(void *env) {
    (void)env;
    static job target = {"B", 2};
    borrowed = task(slow, &target);
    sigil_task_spawn(borrowed);
    sigil_task *waiter = sigil_task_new(await_borrowed, NULL, NULL, NULL);
    sigil_task_spawn(waiter);
    assert(yield_now() == 0);
    /* Drop the only user reference while the waiter still awaits through a borrowed pointer. */
    sigil_task_release(borrowed);
    void *result;
    assert(sigil_task_await(waiter, &result) == 0);
    sigil_task_release(waiter);
    return NULL;
}

static sigil_task *native;

static void idle_poll(uint8_t block) {
    (void)block;
}

static void native_start(sigil_task *started, void *env) {
    (void)started;
    (void)env;
    sigil_task_set_wait_backend(idle_poll, NULL);
}

/* Breaks the stop contract: completes the Task it was asked to stop. */
static void native_stop_completes(void *env) {
    (void)env;
    sigil_task_complete(native, NULL);
}

static void *stop_completes_main(void *env) {
    (void)env;
    native = sigil_task_new_native(native_start, native_stop_completes, NULL, NULL, NULL);
    sigil_task_spawn(native);
    assert(yield_now() == 0);
    sigil_task_cancel(native);
    return NULL;
}

static sigil_task *event;

static void wait_for_event(sigil_task *started, void *env) {
    (void)started;
    (void)env;
}

/* The event arrives at the first poll. */
static void poll_event(uint8_t block) {
    (void)block;
    if (sigil_task_status(event) == SIGIL_TASK_WAITING) sigil_task_complete(event, NULL);
}

/* An operation that finishes inside its start callback. */
static void finish_at_once(sigil_task *started, void *env) {
    if (env != NULL) note(((job *)env)->name);
    sigil_task_complete(started, NULL);
}

static void never_stopped(void *env) {
    (void)env;
    assert(0);
}

static sigil_task *eager_task(job *env) {
    sigil_task *created = sigil_task_new_native(finish_at_once, never_stopped, env, release_env, NULL);
    sigil_task_set_eager(created);
    return created;
}

static void *eager_main(void *env) {
    (void)env;
    static job other = {"other", 1}, first = {"first", 0}, second = {"second", 0};
    sigil_task *ready = task(named, &other);
    sigil_task_spawn(ready);
    sigil_task *spawned = eager_task(&first), *awaited = eager_task(&second);
    note("cold");
    sigil_task_spawn(spawned);
    note("spawned");
    void *result;
    /* Both have an outcome already, but the caller still gives the ready Task its turn. */
    assert(sigil_task_await(awaited, &result) == 0);
    assert(sigil_task_await(spawned, &result) == 0);
    sigil_task_release(spawned);
    sigil_task_release(awaited);
    sigil_task_release(ready);
    sigil_task_set_wait_backend(poll_event, NULL);
    event = sigil_task_new_native(wait_for_event, never_stopped, NULL, NULL, NULL);
    sigil_task_spawn(event);
    int attempts = 0;
    while (sigil_task_status(event) != SIGIL_TASK_DONE && ++attempts < 1000) {
        sigil_task *retry = eager_task(NULL);
        assert(sigil_task_await(retry, &result) == 0);
        sigil_task_release(retry);
    }
    /* A loop of such operations does not starve the event loop. */
    note(attempts < 1000 ? "polled" : "starved");
    sigil_task_release(event);
    return NULL;
}

static void *late_eager(void *env) {
    (void)env;
    static job late = {"late", 0};
    while (yield_now() == 0) {}
    sigil_task *operation = eager_task(&late);
    sigil_task_spawn(operation);
    sigil_task_release(operation);
    return NULL;
}

static void *late_eager_main(void *env) {
    (void)env;
    sigil_task *child = sigil_task_new(late_eager, NULL, NULL, NULL);
    sigil_task_spawn(child);
    sigil_task_release(child);
    assert(yield_now() == 0);
    sigil_task *gone = sigil_task_new(noop, NULL, NULL, NULL);
    sigil_task_cancel(gone);
    void *result;
    assert(sigil_task_await(gone, &result) == 1);
    sigil_task_release(gone);
    return NULL;
}

static void *root_join_main(void *env) {
    (void)env;
    static job child = {"child", 3};
    sigil_task *c = task(slow, &child);
    sigil_task_spawn(c);
    sigil_task_release(c);
    note("main-end");
    return boxed(1);
}

static void *cancelled_main(void *env) {
    (void)env;
    static job child = {"child", 100}, never = {"never", 0};
    sigil_task *c = task(slow, &child);
    sigil_task_spawn(c);
    sigil_task_release(c);
    assert(yield_now() == 0);
    sigil_task *gone = task(named, &never);
    sigil_task_cancel(gone);
    void *result;
    uint8_t cancelled = sigil_task_await(gone, &result);
    sigil_task_release(gone);
    if (cancelled) note("main-unwound");
    return NULL;
}

static sigil_task *left, *right;

static void *await_right(void *env) {
    (void)env;
    void *result;
    sigil_task_await(right, &result);
    return NULL;
}

static void *await_left(void *env) {
    (void)env;
    void *result;
    sigil_task_await(left, &result);
    return NULL;
}

static void *deadlock_main(void *env) {
    (void)env;
    printf("before deadlock\n");
    left = sigil_task_new(await_right, NULL, NULL, NULL);
    right = sigil_task_new(await_left, NULL, NULL, NULL);
    void *result;
    sigil_task_await(left, &result);
    return NULL;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    const char *name = argv[1];
    if (strcmp(name, "order") == 0) return run_main(order_main);
    if (strcmp(name, "shared") == 0) return run_main(shared_main);
    if (strcmp(name, "cancel") == 0) return run_main(cancel_main);
    if (strcmp(name, "scope") == 0) return run_main(scope_main);
    if (strcmp(name, "root_join") == 0) return run_main(root_join_main);
    if (strcmp(name, "cancelled_main") == 0) return run_main(cancelled_main);
    if (strcmp(name, "late_spawn") == 0) return run_main(late_spawn_main);
    if (strcmp(name, "late_spawn_cancelled") == 0) return run_main(late_spawn_cancelled_main);
    if (strcmp(name, "borrowed") == 0) return run_main(borrowed_main);
    if (strcmp(name, "eager") == 0) return run_main(eager_main);
    if (strcmp(name, "late_eager") == 0) return run_main(late_eager_main);
    if (strcmp(name, "stop_completes") == 0) return run_main(stop_completes_main);
    if (strcmp(name, "deadlock") == 0) return run_main(deadlock_main);
    if (strcmp(name, "spawn_outside") == 0) {
        sigil_task *orphan = sigil_task_new(noop, NULL, NULL, NULL);
        sigil_task_spawn(orphan);
    }
    return 2;
}
"""


@pytest.fixture(scope="module", params=MODES)
def executor_binary(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("executor")
    return build_c(directory, PRELUDE + SCENARIOS, [FIBER, EXECUTOR, *sorted(RUNTIME.glob("*.c"))], asan=request.param)


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("order", "main A B C | done 7 env=4 results=4"),
        ("shared", "T w1=1 w2=1 | done -1 env=3 results=1"),
        ("root_join", "main-end child | done 1 env=1 results=2"),
        ("borrowed", "B borrowed-ok | done -1 env=1 results=1"),
    ],
)
def test_spawn_and_await_follow_fifo_order(executor_binary: Path, scenario: str, expected: str) -> None:
    result = run_binary(executor_binary, scenario)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected + "\n"


def test_cancel_is_delivered_at_suspension_points(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "cancel")
    assert result.returncode == 0, result.stderr
    assert (
        result.stdout
        == "probe-cancelled W-cancelled X S D-unwound d1-cancelled d2-cancelled | done -1 env=8 results=2\n"
    )


def test_join_scopes_wait_for_children_and_cancel_on_request(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "scope")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "closing c2 g c1 closed c3-unwound K-unwound J-unwound | done -1 env=5 results=2\n"


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("late_spawn", "m-unwound closed | done -1 env=2 results=0"),
        ("late_spawn_cancelled", "root-unwound | cancelled -1 env=3 results=0"),
    ],
)
def test_cancelling_scope_cancels_tasks_spawned_while_unwinding(
    executor_binary: Path, scenario: str, expected: str
) -> None:
    result = run_binary(executor_binary, scenario)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected + "\n"


def test_cancelled_main_cancels_and_joins_children(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "cancelled_main")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "main-unwound child-unwound | cancelled -1 env=2 results=0\n"
    assert result.stderr == "cancelled\n"


def test_deadlock_aborts_with_message(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "deadlock")
    assert result.returncode != 0
    assert "deadlock: all tasks are waiting" in result.stderr
    assert result.stdout == "before deadlock\n"


def test_spawn_requires_an_active_executor(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "spawn_outside")
    assert result.returncode != 0
    assert "spawn requires an active async executor" in result.stderr


def test_native_stop_that_completes_its_task_traps(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "stop_completes")
    assert result.returncode != 0
    assert "task finished twice" in result.stderr


def test_eager_native_tasks_start_inside_the_spawn_or_the_await(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "eager")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "cold first spawned second other polled | done -1 env=3 results=1\n"


def test_a_cancelled_scope_does_not_start_an_eager_task(executor_binary: Path) -> None:
    result = run_binary(executor_binary, "late_eager")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "| cancelled -1 env=1 results=0\n"
