#define _DEFAULT_SOURCE
#include "../../portability.h"
#include "../../portability.h"
#include "stop.h"

#include "../../tasks/tasks.h"
#include "../duration.h"
#include "../results.h"

#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <unistd.h>
#include <uv.h>

/* Natives of std.system.process that end a service (SEP-069). */

SIGIL_NORETURN void sigil_process_exit(int32_t code);

/* wait_for_stop */

enum { SIGNALS = 2 };
static const int signals[SIGNALS] = {SIGTERM, SIGINT};
static struct sigaction actions_before[SIGNALS];
/* The signal that asked the program to stop, or 0. */
static atomic_int asked;
/* The handler writes one byte, and nobody reads it. So every event loop that watches the pipe wakes up, also one
 * that starts later. */
static uv_file bell[2];

typedef struct stop_wait {
    sigil_task *task;
    struct stop_wait *previous;
    struct stop_wait *next;
} stop_wait;

static SIGIL_THREAD_LOCAL stop_wait *waits;
/* Watches the pipe while a Task of this thread waits. */
static SIGIL_THREAD_LOCAL uv_poll_t *watch;
/* Ends the time of finish_within. */
static SIGIL_THREAD_LOCAL uv_timer_t *timer;

static void free_handle(uv_handle_t *handle) {
    free(handle);
}

static void close_watch(void) {
    if (watch != NULL) uv_close((uv_handle_t *)watch, free_handle);
    watch = NULL;
}

/* A worker that traps can leave both open. */
static void close_handles(void) {
    close_watch();
    if (timer != NULL) uv_close((uv_handle_t *)timer, free_handle);
    timer = NULL;
}

/* It can run in the middle of anything, so it calls only what a signal handler may. The first signal gives both
 * back their old meaning: the second one ends the program, even when no event loop runs. */
static void stop_asked(int number) {
    int saved = errno;
    int none = 0;
    uint8_t is_first = atomic_compare_exchange_strong(&asked, &none, number);
    for (int index = 0; index < SIGNALS; ++index) sigaction(signals[index], &actions_before[index], NULL);
    if (!is_first) {
        raise(number);
    } else if (write(bell[1], "", 1) < 0) {
        abort();
    }
    errno = saved;
}

static void take_signals(void) {
    int error = uv_pipe(bell, 0, 0);
    if (error != 0) {
        /* Also in a worker: another one may wait for this call to end. */
        fprintf(stderr, "wait_for_stop: %s\n", uv_strerror(error));
        abort();
    }
    /* On the signal stack: the fiber that runs may have little room left. */
    struct sigaction action = {.sa_handler = stop_asked, .sa_flags = SA_RESTART | SA_ONSTACK};
    sigemptyset(&action.sa_mask);
    for (int index = 0; index < SIGNALS; ++index) sigaddset(&action.sa_mask, signals[index]);
    for (int index = 0; index < SIGNALS; ++index) sigaction(signals[index], NULL, &actions_before[index]);
    for (int index = 0; index < SIGNALS; ++index) {
        /* A program that was started to ignore a signal, as nohup and a shell script with `&` do, still ignores it. */
        if (actions_before[index].sa_handler != SIG_IGN) sigaction(signals[index], &action, NULL);
    }
}

static void complete_stop(sigil_task *task) {
    int32_t *number = allocate(sizeof(*number));
    *number = atomic_load(&asked);
    sigil_task_complete(task, number);
}

static void bell_rang(uv_poll_t *handle, int status, int events) {
    (void)handle;
    (void)status;
    (void)events;
    while (waits != NULL) {
        stop_wait *wait = waits;
        waits = wait->next;
        if (waits != NULL) waits->previous = NULL;
        complete_stop(wait->task);
    }
    close_watch();
}

static void start_wait(sigil_task *task, void *env) {
    stop_wait *wait = env;
    if (atomic_load(&asked) != 0) {
        complete_stop(task);
        return;
    }
    if (watch == NULL) {
        sigil_uv_before_close(close_handles);
        watch = allocate(sizeof(*watch));
        if (uv_poll_init(sigil_uv_loop(), watch, bell[0]) != 0) abort();
        if (uv_poll_start(watch, UV_READABLE, bell_rang) != 0) abort();
    }
    wait->task = task;
    wait->next = waits;
    if (waits != NULL) waits->previous = wait;
    waits = wait;
}

static void stop_wait_for_stop(void *env) {
    stop_wait *wait = env;
    *(wait->previous != NULL ? &wait->previous->next : &waits) = wait->next;
    if (wait->next != NULL) wait->next->previous = wait->previous;
    if (waits == NULL) close_watch();
}

/* The signals change their meaning with the call, before the Task starts. */
sigil_task *sigil_process_wait_for_stop(void) {
    static pthread_once_t taken = PTHREAD_ONCE_INIT;
    pthread_once(&taken, take_signals);
    return sigil_task_new_native(start_wait, stop_wait_for_stop, allocate(sizeof(stop_wait)), free, free);
}

/* finish_within */

enum { SECOND = 1000000000, MILLISECOND = 1000000 };

/* When this thread has to end, on the clock of uv_hrtime. */
static SIGIL_THREAD_LOCAL uint64_t limit = UINT64_MAX;
static SIGIL_THREAD_LOCAL uint8_t is_over;

uint64_t sigil_stop_time_left(void) {
    if (limit == UINT64_MAX || is_over) return UINT64_MAX;
    uint64_t now = uv_hrtime();
    return now < limit ? limit - now : 0;
}

void sigil_stop_time_over(uint64_t tasks, uint64_t workers) {
    is_over = 1;
    sigil_task_fail_program();
    char parts[2][40] = {"", ""};
    if (tasks > 0) snprintf(parts[0], sizeof(parts[0]), "%llu Task%s", (unsigned long long)tasks, tasks == 1 ? "" : "s");
    if (workers > 0) {
        snprintf(parts[1], sizeof(parts[1]), "%llu worker%s", (unsigned long long)workers, workers == 1 ? "" : "s");
    }
    if (tasks == 0 && workers == 0) strcpy(parts[0], "what was left");
    fprintf(stderr, "finish_within: the time is over; cancelled %s%s%s\n", parts[0],
            tasks > 0 && workers > 0 ? " and " : "", parts[1]);
}

static void time_over(uv_timer_t *handle) {
    (void)handle;
    uint64_t tasks = sigil_task_cancel_all();
    uint64_t workers = sigil_workers != NULL ? sigil_workers->cancel() : 0;
    sigil_stop_time_over(tasks, workers);
}

static void start_timer(void) {
    if (timer == NULL) {
        timer = allocate(sizeof(*timer));
        if (uv_timer_init(sigil_uv_loop(), timer) != 0) abort();
        sigil_uv_before_close(close_handles);
    }
    uv_update_time(sigil_uv_loop());
    uint64_t left = sigil_stop_time_left();
    if (uv_timer_start(timer, time_over, left / MILLISECOND + (left % MILLISECOND != 0), 0) != 0) abort();
    uv_unref((uv_handle_t *)timer);
}

static void leave_now(int number) {
    (void)number;
    _exit(1);
}

/* A thread of its own ends the program one second after the limit, whatever the others do. */
static uv_mutex_t deadline_lock;
static uv_cond_t deadline_changed;
static uint64_t force_deadline;

static void *end_program(void *argument) {
    (void)argument;
    uv_mutex_lock(&deadline_lock);
    for (uint64_t now; (now = uv_hrtime()) < force_deadline;) {
        uint64_t left = force_deadline - now;
        int error = uv_cond_timedwait(&deadline_changed, &deadline_lock, left < SECOND ? left : SECOND);
        if (error != 0 && error != UV_ETIMEDOUT) abort();
    }
    uv_mutex_unlock(&deadline_lock);
    /* Something may hold the output, such as a print to a pipe that nobody reads. */
    struct sigaction action = {.sa_handler = leave_now, .sa_flags = SA_ONSTACK};
    sigaction(SIGALRM, &action, NULL);
    alarm(1);
    fputs("finish_within: something still runs one second later; the program ends now\n", stderr);
    sigil_process_exit(1);
}

static void start_end(uint64_t end) {
    /* Only the main thread publishes deadlines. The watchdog reads them under the lock. */
    static uint8_t started;
    if (started) {
        uv_mutex_lock(&deadline_lock);
        force_deadline = end;
        uv_cond_signal(&deadline_changed);
        uv_mutex_unlock(&deadline_lock);
        return;
    }
    if (uv_mutex_init(&deadline_lock) != 0 || uv_cond_init(&deadline_changed) != 0) abort();
    force_deadline = end;
    started = 1;
    pthread_attr_t attributes;
    pthread_t thread;
    if (pthread_attr_init(&attributes) != 0) abort();
    pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    int error = pthread_create(&thread, &attributes, end_program, NULL);
    pthread_attr_destroy(&attributes);
    if (error == 0) return;
    sigil_report("finish_within: %s", strerror(error));
    sigil_stop(SIGIL_ABORT);
}

void sigil_process_finish_within(const duration *length) {
    uint64_t end = uv_hrtime() + (length->nanoseconds > 0 ? (uint64_t)length->nanoseconds : 0);
    if (end >= limit) return;
    limit = end;
    if (is_over) return;
    if (sigil_task_root_runs()) start_timer();
    if (!sigil_in_worker()) start_end(end + SECOND);
}
