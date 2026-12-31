#define _GNU_SOURCE
#include "../portability.h"
#include "../portability.h"
#include "channel.h"
#include "port.h"
#include "reply.h"
#include "transfer.h"

#include "../fiber/fiber.h"
#include "../std/system/stop.h"
#include "../tasks/tasks.h"

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
#include <uv.h>

/* std.concurrent.worker (SEP-045): each worker is a thread with a runtime of its own.
 *
 * The body of a worker runs on a fiber with the stack of a main thread. A trap goes from any fiber straight to the
 * stack of the thread, which reports it, closes what the worker had open in the system and leaves the rest: its
 * objects may be half changed, so nothing releases them. */

#define WORKER_STACK_SIZE ((size_t)8 << 20)
/* The thread itself only waits and cleans up. A sanitizer puts large thread-local data on its stack, too. */
#define THREAD_STACK_SIZE ((size_t)1 << 20)
#define TRAP_MESSAGE_SIZE 512

/* What the compiler knows of an entry function (src/codegen/workers.py). */
typedef struct {
    void (*call)(void *function, void *argument, void *result);
    /* Initialize the variables of the modules, and release them. */
    void (*start)(void);
    void (*end)(void);
    /* The arguments, as one value. */
    const sigil_message_type *argument;
    /* What the function returns, and what crosses. */
    const sigil_type_ops *returned;
    const sigil_message_type *result;
    /* Turn the first into the second in its place, or NULL when they are the same. */
    void (*prepare)(void *result);
    /* The call gives a Task, which gives the result. */
    uint8_t is_async;
    /* The result is a Result with the error of a join, so the join gives it as it is. */
    uint8_t is_whole;
} worker_entry;

typedef enum { RUNNING, RETURNED, TRAPPED, CANCELLED } worker_outcome;

typedef struct worker_state worker_state;
typedef struct join_wait join_wait;

/* The workers that one runtime started. It ends after all of them. */
typedef struct {
    pthread_mutex_t lock;
    pthread_cond_t ended;
    worker_state *running;
    uint64_t count;
    /* The worker that this runtime runs, or NULL in the main thread. */
    worker_state *self;
} worker_runtime;

struct worker_state {
    const worker_entry *entry;
    void *function;
    void *argument;
    /* The fiber that runs the body, until the thread frees it. */
    sigil_fiber *body;
    worker_runtime *parent;
    worker_state *previous;
    worker_state *next;
    /* How the body ended. Only the thread of the worker reads it. */
    worker_outcome body_outcome;
    pthread_mutex_t lock;
    /* All of the rest is under the lock until the worker ends. Then it belongs to the handle, or to the thread
     * when the program has dropped the handle. */
    uint8_t handle_dropped;
    /* The handles in the result belong to the worker that joins. */
    uint8_t result_adopted;
    /* The worker reads it without the lock, too. */
    atomic_uchar cancel_requested;
    worker_outcome outcome;
    void *result;
    /* Why it trapped. The end of a worker allocates nothing: a worker often traps when no memory is left. */
    char message[TRAP_MESSAGE_SIZE];
    join_wait *waits;
    /* An async entry: where to ask for the cancellation. */
    sigil_port *port;
    sigil_wake cancel;
};

typedef struct sigil_worker {
    uint64_t refcount;
    worker_state *state;
} sigil_worker;

typedef struct {
    sigil_worker *worker;
    const sigil_worker_reply *reply;
    join_wait *wait;
} join_request;

struct join_wait {
    sigil_wake wake;
    join_wait *previous;
    join_wait *next;
    sigil_port *port;
    /* NULL once the Task is cancelled. */
    sigil_task *task;
    join_request *request;
};

typedef struct {
    uint8_t ok;
    sigil_worker *worker;
    std_error error;
} spawn_result;

static worker_runtime main_runtime = {.lock = PTHREAD_MUTEX_INITIALIZER, .ended = PTHREAD_COND_INITIALIZER};
static SIGIL_THREAD_LOCAL worker_runtime *own_runtime;
static SIGIL_THREAD_LOCAL char trap_message[TRAP_MESSAGE_SIZE];
/* The initializers of the modules run in every worker, so a worker that they start would start the next one. */
static SIGIL_THREAD_LOCAL uint8_t initializing;
/* What the trap of this worker closes: the files and the databases. */
enum { TRAP_CLOSERS = 2 };
static SIGIL_THREAD_LOCAL void (*trap_closers[TRAP_CLOSERS])(void);
/* The process ends without its workers. */
static atomic_uchar leaving;

static worker_runtime *runtime_here(void) {
    return own_runtime != NULL ? own_runtime : &main_runtime;
}

/* Cancellation */

/* Its Tasks can go on after the entry function has returned. */
static void cancel_root(sigil_wake *wake) {
    (void)wake;
    sigil_task_cancel_root();
}

static void drop_cancel(sigil_wake *wake) {
    (void)wake;
}

/* A worker without an event loop has no point where it can stop. */
static void request_cancel(worker_state *state) {
    pthread_mutex_lock(&state->lock);
    if (state->outcome == RUNNING && !state->cancel_requested) {
        state->cancel_requested = 1;
        if (state->port != NULL) sigil_port_post(state->port, &state->cancel);
    }
    pthread_mutex_unlock(&state->lock);
}

static uint64_t cancel_workers(worker_runtime *runtime) {
    pthread_mutex_lock(&runtime->lock);
    for (worker_state *state = runtime->running; state != NULL; state = state->next) request_cancel(state);
    uint64_t count = runtime->count;
    pthread_mutex_unlock(&runtime->lock);
    return count;
}

/* The clock of a condition can jump, so the caller looks at the time again. */
static void wait_for_end(worker_runtime *runtime, uint64_t nanoseconds) {
    enum { SECOND = 1000000000 };
    struct timespec end;
    clock_gettime(CLOCK_REALTIME, &end);
    if (nanoseconds > SECOND) nanoseconds = SECOND;
    end.tv_nsec += (long)nanoseconds;
    end.tv_sec += end.tv_nsec / SECOND;
    end.tv_nsec %= SECOND;
    pthread_cond_timedwait(&runtime->ended, &runtime->lock, &end);
}

static void wait_for_workers(worker_runtime *runtime) {
    pthread_mutex_lock(&runtime->lock);
    while (runtime->count > 0) {
        uint64_t left = sigil_stop_time_left();
        if (left == UINT64_MAX) {
            pthread_cond_wait(&runtime->ended, &runtime->lock);
        } else if (left > 0) {
            wait_for_end(runtime, left);
        } else {
            pthread_mutex_unlock(&runtime->lock);
            sigil_stop_time_over(0, cancel_workers(runtime));
            pthread_mutex_lock(&runtime->lock);
        }
    }
    pthread_mutex_unlock(&runtime->lock);
}

/* What the rest of the runtime asks for */

static uint8_t in_worker(void) {
    return own_runtime != NULL;
}

static void report(const char *message) {
    snprintf(trap_message, sizeof(trap_message), "%s", message);
}

static void trap(void) {
    sigil_fiber_abandon();
}

static uint64_t cancel_own(void) {
    return cancel_workers(runtime_here());
}

static void leave(void) {
    atomic_store(&leaving, 1);
}

static void end_program(void) {
    if (atomic_load(&leaving)) return;
    sigil_channels_stop();
    sigil_channels_leave();
    wait_for_workers(&main_runtime);
    if (!sigil_task_program_failed()) return;
    /* A worker did not end in time, and nothing else can change the status at this point. */
    fflush(NULL);
    _exit(1);
}

static uint8_t cancel_waits(void) {
    return own_runtime != NULL && atomic_load_explicit(&own_runtime->self->cancel_requested, memory_order_relaxed);
}

static void when_trapped(void (*close)(void)) {
    size_t index = 0;
    while (index < TRAP_CLOSERS && trap_closers[index] != NULL && trap_closers[index] != close) ++index;
    if (index == TRAP_CLOSERS) abort();
    trap_closers[index] = close;
}

static const sigil_worker_hooks hooks = {in_worker, report, trap, cancel_own, leave, cancel_waits, when_trapped};

/* A failure that generated code finds. A program without workers has the trap instruction here. */
SIGIL_NORETURN void sigil_worker_trap(void) {
    if (in_worker()) trap();
    __builtin_trap();
}

/* The life of a worker */

static void free_state(worker_state *state) {
    if (state->outcome == RETURNED) sigil_message_release(state->entry->result, state->result);
    if (state->port != NULL) sigil_port_release(state->port);
    pthread_mutex_destroy(&state->lock);
    free(state->result);
    free(state);
}

static void drop_argument(worker_state *state) {
    if (state->argument == NULL) return;
    sigil_message_release(state->entry->argument, state->argument);
    free(state->argument);
    state->argument = NULL;
}

static worker_outcome run_async(worker_state *state) {
    sigil_port *port = sigil_port_here();
    sigil_port_retain(port);
    sigil_task *root = NULL;
    state->entry->call(state->function, state->argument, &root);
    drop_argument(state);
    pthread_mutex_lock(&state->lock);
    state->cancel.run = cancel_root;
    state->cancel.drop = drop_cancel;
    state->port = port;
    if (state->cancel_requested) sigil_port_post(port, &state->cancel);
    pthread_mutex_unlock(&state->lock);
    void *box = NULL;
    uint8_t cancelled = sigil_task_run_root(root, &box);
    if (!cancelled && box != NULL) sigil_value_copy(state->entry->returned, state->result, box);
    sigil_task_release(root);
    return cancelled ? CANCELLED : RETURNED;
}

static void worker_body(void *argument) {
    worker_state *state = argument;
    sigil_message_adopt(state->entry->argument, state->argument);
    initializing = 1;
    state->entry->start();
    initializing = 0;
    worker_outcome outcome = RETURNED;
    if (state->entry->is_async) {
        outcome = run_async(state);
    } else {
        state->entry->call(state->function, state->argument, state->result);
        drop_argument(state);
    }
    if (outcome == RETURNED && state->entry->prepare != NULL) state->entry->prepare(state->result);
    state->entry->end();
    if (outcome == RETURNED) sigil_transfer(state->entry->result, state->result);
    state->body_outcome = outcome;
}

static void free_wait(join_wait *wait) {
    sigil_port_release(wait->port);
    free(wait);
}

/* Give the outcome to those who wait for it, and the state to its last owner. */
static void end_worker(worker_state *state, worker_outcome outcome) {
    worker_runtime *parent = state->parent;
    pthread_mutex_lock(&parent->lock);
    if (state->next != NULL) state->next->previous = state->previous;
    *(state->previous != NULL ? &state->previous->next : &parent->running) = state->next;
    pthread_mutex_unlock(&parent->lock);

    pthread_mutex_lock(&state->lock);
    state->outcome = outcome;
    join_wait *wait = state->waits;
    state->waits = NULL;
    uint8_t dropped = state->handle_dropped;
    while (wait != NULL) {
        join_wait *next = wait->next;
        if (!sigil_port_post(wait->port, &wait->wake)) free_wait(wait);
        wait = next;
    }
    pthread_mutex_unlock(&state->lock);
    if (dropped) free_state(state);

    /* The parent can end as soon as it sees the count, and its runtime with it. */
    pthread_mutex_lock(&parent->lock);
    --parent->count;
    pthread_cond_signal(&parent->ended);
    pthread_mutex_unlock(&parent->lock);
}

/* Give back to the system what the worker has open. No code of the program runs, and none of its objects changes. */
static void close_after_trap(void) {
    if (sigil_uv_can_close()) sigil_task_forget_waits();
    sigil_channels_stop();
    sigil_port_abandon();
    sigil_uv_abandon();
    sigil_task_discard_stacks();
    /* After the loop, whose threads can still use a database. */
    for (size_t index = 0; index < TRAP_CLOSERS && trap_closers[index] != NULL; ++index) trap_closers[index]();
}

static void *worker_thread(void *argument) {
    worker_state *state = argument;
    worker_runtime runtime = {.self = state};
    if (pthread_mutex_init(&runtime.lock, NULL) != 0 || pthread_cond_init(&runtime.ended, NULL) != 0) abort();
    own_runtime = &runtime;
    sigil_fiber *body = state->body;
    sigil_fiber_thread_start();
    sigil_fiber_resume(body);
    worker_outcome outcome;
    if (sigil_fiber_is_finished(body)) {
        outcome = state->body_outcome;
    } else {
        outcome = TRAPPED;
        /* Nobody reads it before the outcome of the worker. */
        strcpy(state->message, trap_message[0] != '\0' ? trap_message : "invalid operation");
        sigil_assert_return_stdout();
        fflush(stdout);
        fprintf(stderr, "worker trapped: %s\n", state->message);
        sigil_contract_report_clause();
        close_after_trap();
    }
    sigil_channels_leave();
    if (outcome != RETURNED) cancel_workers(&runtime);
    sigil_fiber_discard(body);
    sigil_fiber_thread_end();
    wait_for_workers(&runtime);
    pthread_cond_destroy(&runtime.ended);
    pthread_mutex_destroy(&runtime.lock);
    end_worker(state, outcome);
    return NULL;
}

/* Natives */

static int start_thread(worker_state *state) {
    pthread_attr_t attributes;
    int error = pthread_attr_init(&attributes);
    if (error != 0) return error;
    pthread_t thread;
    error = pthread_attr_setstacksize(&attributes, THREAD_STACK_SIZE);
    if (error == 0) error = pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    if (error == 0) error = pthread_create(&thread, &attributes, worker_thread, state);
    pthread_attr_destroy(&attributes);
    return error;
}

/* Start the thread of a worker. Return NULL, or why the system refuses, with its errno. */
static const char *start_worker(worker_state *state, int *number) {
    /* The caller needs a loop for the join. It opens first, while the system has descriptors. */
    int status = sigil_task_root_runs() ? sigil_uv_open() : 0;
    if (status != 0) {
        *number = -status;
        return uv_strerror(status);
    }
    state->body = sigil_fiber_new_sized(worker_body, state, WORKER_STACK_SIZE);
    if (state->body == NULL) return strerror(*number = errno);
    worker_runtime *parent = state->parent;
    pthread_mutex_lock(&parent->lock);
    int error = start_thread(state);
    if (error == 0) {
        /* The thread cannot end before it gets this lock. */
        state->next = parent->running;
        if (parent->running != NULL) parent->running->previous = state;
        parent->running = state;
        ++parent->count;
    }
    pthread_mutex_unlock(&parent->lock);
    if (error == 0) return NULL;
    sigil_fiber_free(state->body);
    return strerror(*number = error);
}

static std_error spawn_error(cause why, const char *problem) {
    char message[256];
    snprintf(message, sizeof(message), "spawn: %s", problem);
    return new_error(why, text(message));
}

/* The Error of an entry becomes an error of the join. An Error is two pointers, too. Takes over the message. */
void sigil_worker_failed(std_error *error, sigil_string *message) {
    *error = new_error(because(WORKER_FAILED), message);
}

/* The worker takes the argument, and the caller gives its reference. */
void sigil_worker_spawn(const worker_entry *entry, void *function, void *argument, spawn_result *result) {
    if (sigil_workers == NULL) {
        /* The first worker: no other thread reads this yet. */
        sigil_workers = &hooks;
        atexit(end_program);
    }
    worker_state *state = allocate(sizeof(*state));
    if (pthread_mutex_init(&state->lock, NULL) != 0) abort();
    state->entry = entry;
    state->function = function;
    state->argument = allocate((size_t)entry->argument->ops->size);
    memcpy(state->argument, argument, (size_t)entry->argument->ops->size);
    sigil_transfer(entry->argument, state->argument);
    state->result = allocate((size_t)entry->result->ops->size);
    state->parent = runtime_here();
    *result = (spawn_result){0};
    const char *problem = NULL;
    int number = 0;
    if (initializing) {
        problem = "a worker cannot start another one while it initializes its modules";
        result->error = spawn_error(because(WORKER_INVALID_ARGUMENT), problem);
    } else if ((problem = start_worker(state, &number)) != NULL) {
        result->error = spawn_error(because_other(WORKER_OTHER, number), problem);
    }
    if (problem != NULL) {
        drop_argument(state);
        free_state(state);
        return;
    }
    result->ok = 1;
    result->worker = allocate(sizeof(*result->worker));
    *result->worker = (sigil_worker){1, state};
}

void sigil_worker_retain(sigil_worker *worker) {
    if (worker != NULL) ++worker->refcount;
}

void sigil_worker_release(sigil_worker *worker) {
    if (sigil_release_tracer != NULL) return;
    if (worker == NULL || --worker->refcount > 0) return;
    worker_state *state = worker->state;
    free(worker);
    pthread_mutex_lock(&state->lock);
    uint8_t ended = state->outcome != RUNNING;
    state->handle_dropped = 1;
    pthread_mutex_unlock(&state->lock);
    if (ended) free_state(state);
}

void sigil_worker_cancel(sigil_worker *worker) {
    request_cancel(worker->state);
}

int32_t sigil_worker_cpu_count(void) {
    cpu_set_t allowed;
    CPU_ZERO(&allowed);
    /* It fails on a machine with more processors than the set has. */
    if (sched_getaffinity(0, sizeof(allowed), &allowed) != 0) return CPU_SETSIZE;
    return CPU_COUNT(&allowed);
}

/* Join. Only the runtime that started a worker has its handle, so only its thread touches the result from here on:
 * every Task that waits gets a reference to the same value. */

static void *join_reply(const join_request *request) {
    worker_state *state = request->worker->state;
    if (state->outcome == TRAPPED) return failed_reply(request->reply, because(WORKER_TRAPPED), state->message);
    if (state->outcome == CANCELLED) {
        return failed_reply(request->reply, because(WORKER_CANCELLED), "join: the worker was cancelled");
    }
    if (!state->result_adopted) sigil_message_adopt(state->entry->result, state->result);
    state->result_adopted = 1;
    uint8_t *result = new_reply(request->reply, 1);
    sigil_value_copy(state->entry->result->ops, result + (state->entry->is_whole ? 0 : request->reply->value_offset),
                     state->result);
    return result;
}

static void worker_ended(sigil_wake *wake) {
    join_wait *wait = (join_wait *)wake;
    if (wait->task != NULL) {
        wait->request->wait = NULL;
        sigil_task_complete(wait->task, join_reply(wait->request));
    }
    free_wait(wait);
}

static void drop_join(sigil_wake *wake) {
    free_wait((join_wait *)wake);
}

static void start_join(sigil_task *task, void *env) {
    join_request *request = env;
    worker_state *state = request->worker->state;
    sigil_port *port = sigil_port_here();
    pthread_mutex_lock(&state->lock);
    uint8_t running = state->outcome == RUNNING;
    if (running) {
        join_wait *wait = allocate(sizeof(*wait));
        sigil_port_retain(port);
        *wait = (join_wait){{NULL, worker_ended, drop_join}, NULL, state->waits, port, task, request};
        if (state->waits != NULL) state->waits->previous = wait;
        state->waits = wait;
        request->wait = wait;
    }
    pthread_mutex_unlock(&state->lock);
    if (!running) sigil_task_complete(task, join_reply(request));
}

static void stop_join(void *env) {
    join_request *request = env;
    worker_state *state = request->worker->state;
    join_wait *wait = request->wait;
    if (wait == NULL) return;
    request->wait = NULL;
    pthread_mutex_lock(&state->lock);
    uint8_t queued = state->outcome == RUNNING;
    if (queued) {
        if (wait->next != NULL) wait->next->previous = wait->previous;
        *(wait->previous != NULL ? &wait->previous->next : &state->waits) = wait->next;
    }
    pthread_mutex_unlock(&state->lock);
    /* Otherwise the wake is on its way, and frees the wait. */
    wait->task = NULL;
    if (queued) free_wait(wait);
}

static void release_join(void *env) {
    join_request *request = env;
    sigil_worker_release(request->worker);
    free(request);
}

sigil_task *sigil_worker_join(sigil_worker *worker, const sigil_worker_reply *reply) {
    join_request *request = allocate(sizeof(*request));
    *request = (join_request){worker, reply, NULL};
    sigil_worker_retain(worker);
    return sigil_task_new_native(start_join, stop_join, request, release_join, release_reply);
}
