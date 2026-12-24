#define _GNU_SOURCE
#include "port.h"
#include "transfer.h"

#include "../fiber/fiber.h"
#include "../std/results.h"
#include "../tasks/tasks.h"

#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>

/* std.worker (SEP-045): each worker is a thread with a runtime of its own.
 *
 * The body of a worker runs on a fiber with the stack of a main thread. A trap goes from any fiber straight to the
 * stack of the thread, which reports it, closes what the worker had open and leaves the rest: its objects may be
 * half changed, so nothing releases them. */

#define WORKER_STACK_SIZE ((size_t)8 << 20)
/* The thread itself only waits and cleans up. A sanitizer puts large thread-local data on its stack, too. */
#define THREAD_STACK_SIZE ((size_t)1 << 20)

/* What the compiler knows of an entry function (src/codegen/workers.py). */
typedef struct {
    void (*call)(void *function, void *argument, void *result);
    /* Initialize the variables of the modules, and release them. */
    void (*start)(void);
    void (*end)(void);
    const sigil_message_type *argument;
    const sigil_message_type *result;
    /* The call gives a Task, which gives the result. */
    uint8_t is_async;
} worker_entry;

/* The Result that a Task gives: where its parts are, and how to release it. */
typedef struct {
    const sigil_type_ops *ops;
    uint64_t value_offset;
    uint64_t error_offset;
} worker_reply;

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
    worker_runtime *parent;
    worker_state *previous;
    worker_state *next;
    /* How the body ended. Only the thread of the worker reads it. */
    worker_outcome body_outcome;
    pthread_mutex_t lock;
    /* All of the rest is under the lock until the worker ends. Then it belongs to the handle, or to the thread
     * when the program has dropped the handle. */
    uint8_t handle_dropped;
    uint8_t cancel_requested;
    worker_outcome outcome;
    void *result;
    char *message;
    join_wait *waits;
    /* An async entry: its Task, and where to ask for the cancellation. */
    sigil_task *root;
    sigil_port *port;
    sigil_wake cancel;
};

typedef struct sigil_worker {
    uint64_t refcount;
    worker_state *state;
} sigil_worker;

typedef struct {
    sigil_worker *worker;
    const worker_reply *reply;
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
static _Thread_local worker_runtime *own_runtime;
static _Thread_local char trap_message[512];
/* The process ends without its workers. */
static atomic_uchar leaving;

static worker_runtime *runtime_here(void) {
    return own_runtime != NULL ? own_runtime : &main_runtime;
}

/* Cancellation */

static void cancel_root(sigil_wake *wake) {
    worker_state *state = (worker_state *)((char *)wake - offsetof(worker_state, cancel));
    sigil_task_cancel(state->root);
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

static void cancel_workers(worker_runtime *runtime) {
    pthread_mutex_lock(&runtime->lock);
    for (worker_state *state = runtime->running; state != NULL; state = state->next) request_cancel(state);
    pthread_mutex_unlock(&runtime->lock);
}

static void wait_for_workers(worker_runtime *runtime) {
    pthread_mutex_lock(&runtime->lock);
    while (runtime->count > 0) pthread_cond_wait(&runtime->ended, &runtime->lock);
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

static void cancel_all(void) {
    cancel_workers(&main_runtime);
}

static void leave(void) {
    atomic_store(&leaving, 1);
}

static void end_program(void) {
    if (!atomic_load(&leaving)) wait_for_workers(&main_runtime);
}

static const sigil_worker_hooks hooks = {in_worker, report, trap, cancel_all, leave};

/* A failure that generated code finds. A program without workers has the trap instruction here. */
_Noreturn void sigil_worker_trap(void) {
    if (in_worker()) trap();
    __builtin_trap();
}

/* The life of a worker */

static void free_state(worker_state *state) {
    if (state->outcome == RETURNED) sigil_message_release(state->entry->result, state->result);
    if (state->port != NULL) sigil_port_release(state->port);
    pthread_mutex_destroy(&state->lock);
    free(state->result);
    free(state->message);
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
    state->root = root;
    state->port = port;
    if (state->cancel_requested) sigil_port_post(port, &state->cancel);
    pthread_mutex_unlock(&state->lock);
    void *box = NULL;
    uint8_t cancelled = sigil_task_run_root(root, &box);
    if (!cancelled && box != NULL) sigil_value_copy(state->entry->result->ops, state->result, box);
    sigil_task_release(root);
    return cancelled ? CANCELLED : RETURNED;
}

static void worker_body(void *argument) {
    worker_state *state = argument;
    state->entry->start();
    worker_outcome outcome = RETURNED;
    if (state->entry->is_async) {
        outcome = run_async(state);
    } else {
        state->entry->call(state->function, state->argument, state->result);
        drop_argument(state);
    }
    state->entry->end();
    if (outcome == RETURNED) sigil_transfer(state->entry->result, state->result);
    state->body_outcome = outcome;
}

static void free_wait(join_wait *wait) {
    sigil_port_release(wait->port);
    free(wait);
}

/* Give the outcome to those who wait for it, and the state to its last owner. */
static void end_worker(worker_state *state, worker_outcome outcome, char *message) {
    worker_runtime *parent = state->parent;
    pthread_mutex_lock(&parent->lock);
    if (state->next != NULL) state->next->previous = state->previous;
    *(state->previous != NULL ? &state->previous->next : &parent->running) = state->next;
    pthread_mutex_unlock(&parent->lock);

    pthread_mutex_lock(&state->lock);
    state->outcome = outcome;
    state->message = message;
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

static void *worker_thread(void *argument) {
    worker_state *state = argument;
    worker_runtime runtime = {.self = state};
    if (pthread_mutex_init(&runtime.lock, NULL) != 0 || pthread_cond_init(&runtime.ended, NULL) != 0) abort();
    own_runtime = &runtime;
    sigil_fiber *body = sigil_fiber_new_sized(worker_body, state, WORKER_STACK_SIZE);
    sigil_fiber_resume(body);
    worker_outcome outcome;
    char *message = NULL;
    if (sigil_fiber_is_finished(body)) {
        outcome = state->body_outcome;
    } else {
        outcome = TRAPPED;
        message = strdup(trap_message[0] != '\0' ? trap_message : "invalid operation");
        if (message == NULL) sigil_abort_oom();
        fflush(stdout);
        fprintf(stderr, "worker trapped: %s\n", message);
        sigil_port_abandon();
        sigil_uv_abandon();
    }
    if (outcome != RETURNED) cancel_workers(&runtime);
    sigil_fiber_discard(body);
    sigil_fiber_thread_end();
    wait_for_workers(&runtime);
    pthread_cond_destroy(&runtime.ended);
    pthread_mutex_destroy(&runtime.lock);
    end_worker(state, outcome, message);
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
    worker_runtime *parent = state->parent = runtime_here();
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
    *result = (spawn_result){0};
    if (error != 0) {
        char message[256];
        snprintf(message, sizeof(message), "spawn: %s", strerror(error));
        result->error = (std_error){text("worker_failure"), text(message)};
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

/* A Task result: a Result behind the address of the function table that releases it. */

typedef union {
    const sigil_type_ops *ops;
    max_align_t alignment;
} reply_header;

static void release_reply(void *result) {
    reply_header *header = (reply_header *)result - 1;
    header->ops->release(result);
    free(header);
}

static uint8_t *new_reply(const worker_reply *reply, uint8_t ok) {
    reply_header *header = allocate(sizeof(*header) + (size_t)reply->ops->size);
    header->ops = reply->ops;
    uint8_t *result = (uint8_t *)(header + 1);
    *result = ok;
    return result;
}

static void *failed_reply(const worker_reply *reply, const char *code, const char *message) {
    uint8_t *result = new_reply(reply, 0);
    std_error error = {text(code), text(message)};
    memcpy(result + reply->error_offset, &error, sizeof(error));
    return result;
}

/* Join. Only the runtime that started a worker has its handle, so only its thread touches the result from here on:
 * every Task that waits gets a reference to the same value. */

static void *join_reply(const join_request *request) {
    const worker_state *state = request->worker->state;
    if (state->outcome == TRAPPED) return failed_reply(request->reply, "trapped", state->message);
    if (state->outcome == CANCELLED) return failed_reply(request->reply, "cancelled", "join: the worker was cancelled");
    uint8_t *result = new_reply(request->reply, 1);
    sigil_value_copy(state->entry->result->ops, result + request->reply->value_offset, state->result);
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

static void start_join(sigil_task *task, void *env) {
    join_request *request = env;
    worker_state *state = request->worker->state;
    sigil_port *port = sigil_port_here();
    pthread_mutex_lock(&state->lock);
    uint8_t running = state->outcome == RUNNING;
    if (running) {
        join_wait *wait = allocate(sizeof(*wait));
        sigil_port_retain(port);
        *wait = (join_wait){{NULL, worker_ended}, NULL, state->waits, port, task, request};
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

sigil_task *sigil_worker_join(sigil_worker *worker, const worker_reply *reply) {
    join_request *request = allocate(sizeof(*request));
    *request = (join_request){worker, reply, NULL};
    sigil_worker_retain(worker);
    return sigil_task_new_native(start_join, stop_join, request, release_join, release_reply);
}
