#include "sqlite.h"

#include <uv.h>

#include "../../../tasks/tasks.h"

/* Requests of async code. A thread of libuv performs one at a time for each connection, in the order of the calls. */

typedef struct {
    uv_work_t work;
    request *asked;
} job;

static void run_next(connection *used);

static void perform(uv_work_t *work) {
    job *running = work->data;
    sigil_sqlite_perform(running->asked);
}

static void performed(uv_work_t *work, int status) {
    (void)status; /* no job is cancelled */
    static uint8_t none;
    job *running = work->data;
    request *asked = running->asked;
    connection *used = asked->connection;
    free(running);
    used->running = 0;
    sigil_sqlite_answered(asked);
    if (asked->task != NULL) sigil_task_complete(asked->task, &none);
    sigil_sqlite_connection_retain(used);
    sigil_sqlite_request_release(asked);
    run_next(used);
    sigil_sqlite_connection_release(used);
}

static void run_next(connection *used) {
    if (used->running || used->first == NULL) return;
    request *asked = used->first;
    used->first = asked->next;
    if (used->first == NULL) used->last = NULL;
    asked->queued = 0;
    used->running = 1;
    job *running = allocate(sizeof(*running));
    running->asked = asked;
    running->work.data = running;
    if (uv_queue_work(sigil_uv_loop(), &running->work, perform, performed) != 0) abort();
}

/* The queue holds a reference until the request is done. */
static uint8_t submit(request *asked) {
    /* A module variable can go away after the loop. Nothing is running then. */
    if (!sigil_task_root_runs()) return 0;
    connection *used = asked->connection;
    sigil_sqlite_request_retain(asked);
    asked->queued = 1;
    if (asked->kind == REQUEST_END) {
        /* The calls that wait came after the program let go of the transaction. */
        asked->next = used->first;
        used->first = asked;
    } else if (used->last != NULL) {
        used->last->next = asked;
    } else {
        used->first = asked;
    }
    if (asked->next == NULL) used->last = asked;
    run_next(used);
    return 1;
}

static void start(sigil_task *task, void *env) {
    request *asked = env;
    asked->task = task;
    asked->connection->submit = submit;
    submit(asked);
}

static void cancel(void *env) {
    request *asked = env;
    connection *used = asked->connection;
    asked->task = NULL;
    atomic_store_explicit(&asked->stop, 1, memory_order_relaxed);
    if (!asked->queued) return; /* The thread stops soon, and `performed` releases the request. */
    request **place = &used->first;
    request *before = NULL;
    while (*place != asked) {
        before = *place;
        place = &before->next;
    }
    *place = asked->next;
    if (used->last == asked) used->last = before;
    asked->queued = 0;
    sigil_sqlite_request_release(asked);
}

static void release_env(void *env) {
    sigil_sqlite_request_release(env);
}

sigil_task *sigil_sqlite_later(request *asked) {
    sigil_sqlite_request_retain(asked);
    return sigil_task_new_native(start, cancel, asked, release_env, NULL);
}
