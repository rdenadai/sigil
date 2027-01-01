#define _DEFAULT_SOURCE
#include "../portability.h"
#include "tasks.h"

#include "../runtime_internal.h"

#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>
#include <uv.h>

/* The libuv wait backend. Only async programs compile and link this file.
 * Callbacks run on the loop thread and only queue Tasks; Sigil code never runs
 * inside them, and no Sigil retain or release happens on a libuv worker. */

/* The loop of this thread, or NULL. A worker that traps in a callback leaves it as it is, so it cannot be a part of
 * the thread. */
static SIGIL_THREAD_LOCAL uv_loop_t *loop;
/* libuv runs, so the code that runs now is a callback. */
static SIGIL_THREAD_LOCAL uint8_t running;
/* One for the streams, one for the listeners, one for the child processes, one for the workers, one for the
 * end of a service. */
enum { CLOSERS = 5 };
static SIGIL_THREAD_LOCAL void (*close_open_handles[CLOSERS])(void);

static void run_loop(uv_run_mode mode) {
    running = 1;
    uv_run(loop, mode);
    running = 0;
}

static void poll_loop(uint8_t block) {
    run_loop(block ? UV_RUN_ONCE : UV_RUN_NOWAIT);
}

static void close_handles_left(void) {
    for (size_t index = 0; index < CLOSERS && close_open_handles[index] != NULL; ++index) {
        close_open_handles[index]();
    }
}

static void close_loop(void) {
    close_handles_left();
    /* No operation has a Task any more; this runs pending close callbacks and waits for DNS workers that cannot stop. */
    run_loop(UV_RUN_DEFAULT);
    if (uv_loop_close(loop) != 0) abort();
    free(loop);
    loop = NULL;
}

/* A process can start with a closed stdin, stdout or stderr. The loop's own descriptors would take
 * those numbers, and libuv aborts when it closes one of them. It also aborts when the first loop of a
 * process gets no descriptors for its signal pipe, so this returns 0 if the system has too few. */
static uint8_t prepare_descriptors(void) {
    enum { NEEDED = 4 }; /* epoll, an eventfd, and the two ends of the pipe */
    int descriptor;
    do {
        descriptor = open("/dev/null", O_RDWR);
    } while (descriptor >= 0 && descriptor <= STDERR_FILENO);
    int spare[NEEDED] = {descriptor};
    int count = descriptor >= 0;
    while (count > 0 && count < NEEDED && (spare[count] = dup(descriptor)) >= 0) ++count;
    uint8_t enough = count == NEEDED || (errno != EMFILE && errno != ENFILE);
    while (count > 0) close(spare[--count]);
    return enough;
}

int sigil_uv_open(void) {
    if (loop != NULL) return 0;
    if (!prepare_descriptors()) return UV_EMFILE;
    uv_loop_t *opened = malloc(sizeof(*opened));
    if (opened == NULL) sigil_abort_oom();
    int error = uv_loop_init(opened);
    if (error != 0) {
        free(opened);
        return error;
    }
    loop = opened;
    sigil_task_set_wait_backend(poll_loop, close_loop);
    return 0;
}

uv_loop_t *sigil_uv_loop(void) {
    int error = sigil_uv_open();
    if (error != 0) {
        sigil_report("cannot open an event loop: %s", uv_strerror(error));
        sigil_stop(SIGIL_ABORT);
    }
    return loop;
}

void sigil_uv_before_close(void (*close_handles)(void)) {
    size_t index = 0;
    while (index < CLOSERS && close_open_handles[index] != NULL && close_open_handles[index] != close_handles) ++index;
    if (index == CLOSERS) abort();
    close_open_handles[index] = close_handles;
}

static void reap_child(uv_handle_t *handle, void *argument) {
    (void)argument;
    if (handle->type == UV_PROCESS) waitpid(uv_process_get_pid((uv_process_t *)handle), NULL, 0);
}

uint8_t sigil_uv_can_close(void) {
    return loop != NULL && !running;
}

void sigil_uv_abandon(void) {
    if (loop == NULL) return;
    if (!running) {
        close_loop();
        return;
    }
    /* `uv_run` cannot start again, so the loop stays: its signal pipe is on a list of libuv, and only callbacks could
     * take it off. */
    close_handles_left();
    uv_walk(loop, reap_child, NULL);
    loop = NULL;
}

typedef struct {
    uv_timer_t handle;
    sigil_task *task;
    void *result;
    sigil_task *work;
} sleep_timer;

typedef struct {
    uint64_t milliseconds;
    void *result;
    sigil_task *work; /* cancelled when the time is over, or NULL */
    sleep_timer *timer;
} sleep_request;

static void timer_closed(uv_handle_t *handle) {
    free(handle->data);
}

static void timer_fired(uv_timer_t *handle) {
    sleep_timer *timer = handle->data;
    uv_close((uv_handle_t *)handle, timer_closed);
    sigil_task_complete(timer->task, timer->result);
    if (timer->work != NULL) sigil_task_cancel(timer->work);
}

static void sleep_start(sigil_task *task, void *env) {
    sleep_request *request = env;
    sleep_timer *timer = malloc(sizeof(*timer));
    if (timer == NULL) sigil_abort_oom();
    timer->task = task;
    timer->result = request->result;
    timer->work = request->work;
    if (uv_timer_init(sigil_uv_loop(), &timer->handle) != 0) abort();
    timer->handle.data = timer;
    request->timer = timer;
    /* The loop clock is cached since the last poll; CPU work since then would shorten the sleep.
     * A zero timeout fires on the next loop turn instead of spinning. */
    uv_update_time(sigil_uv_loop());
    if (uv_timer_start(&timer->handle, timer_fired, request->milliseconds, 0) != 0) abort();
}

static void sleep_cancel(void *env) {
    sleep_request *request = env;
    uv_timer_stop(&request->timer->handle);
    uv_close((uv_handle_t *)&request->timer->handle, timer_closed);
}

static sigil_task *new_sleep(uint64_t milliseconds, void *result, sigil_task *work) {
    sleep_request *request = malloc(sizeof(*request));
    if (request == NULL) sigil_abort_oom();
    *request = (sleep_request){milliseconds, result, work, NULL};
    return sigil_task_new_native(sleep_start, sleep_cancel, request, free, NULL);
}

sigil_task *sigil_task_sleep(uint64_t milliseconds, void *result) {
    return new_sleep(milliseconds, result, NULL);
}

sigil_task *sigil_task_alarm(uint64_t milliseconds, sigil_task *work) {
    return new_sleep(milliseconds, NULL, work);
}
