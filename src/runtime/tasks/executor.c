#include "../portability.h"
#include "tasks.h"

#include "../fiber/fiber.h"
#include "../runtime_internal.h"

#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>

struct sigil_task {
    uint64_t refcount;
    uint8_t state;
    uint8_t cancel_requested;
    /* An await or join returned 1, so the body is unwinding and its result is discarded. */
    uint8_t cancel_delivered;
    /* Started by a spawn, which promises that the operation runs even when the handle is dropped. */
    uint8_t spawned;
    uint8_t eager;
    /* An await gave the result to its Task. */
    uint8_t received;
    /* Parked in sigil_task_settle, which outlives the cancellation of its Task. */
    uint8_t settling;
    /* Open cleanup regions (SEP-123). A cancel is recorded, but not delivered, while one is open. */
    uint32_t shield;
    /* The failing Task of a test, or one that waits for it: it does not run again. */
    uint8_t held;
    /* Started by the body of an injected test, or by a Task that was. */
    uint8_t body_owned;
    void *test; /* sigil_test_slot */
    sigil_task_body body;
    sigil_task_native_start start;
    sigil_task_native_cancel stop;
    void *env;
    sigil_task_release_fn release_env;
    void *result;
    sigil_task_release_fn release_result;
    sigil_fiber *fiber;
    sigil_task *ready_next;
    /* Tasks parked in an await on this Task. */
    sigil_task *waiters_head;
    sigil_task *waiters_tail;
    /* What this Task is parked on, and its links in that Task's waiter list. */
    sigil_task *awaited;
    sigil_task_scope *joining;
    sigil_task *wait_prev;
    sigil_task *wait_next;
    /* The scope this Task belongs to once started, and its links among the members. */
    sigil_task_scope *owner;
    sigil_task *member_prev;
    sigil_task *member_next;
    /* Innermost scope opened by this Task, or NULL to start children in `owner`. */
    sigil_task_scope *scope;
};

struct sigil_task_scope {
    sigil_task_scope *parent;
    sigil_task *members;
    uint64_t live;
    sigil_task *closer;
    /* Set once the members are cancelled: Tasks started into it later are cancelled too. */
    uint8_t cancelling;
};

/* One for each worker, and one for the main thread. */
static SIGIL_THREAD_LOCAL struct {
    uint8_t active;
    sigil_task *main;
    sigil_task *current;
    sigil_task *ready_head;
    sigil_task *ready_tail;
    sigil_task_scope root;
    /* Holds the Tasks of cleanups, which no cancel of the program reaches. */
    sigil_task_scope detached;
    /* Started native operations: the backend will wake their Tasks. */
    uint64_t native_pending;
    /* Cancelled Tasks in the ready queue. */
    uint64_t cancelled_ready;
    void (*poll)(uint8_t block);
    void (*shutdown)(void);
    /* A failed assertion of a test has cancelled the other Tasks: a second one does not do it again. */
    uint8_t draining;
    /* The Task in which a failed assertion releases the scopes of a test. */
    sigil_task *unwinder;
    /* A shielded wait, as that of a release, ended with a cancelled Task. */
    uint8_t cut_release;
} executor;

/* A mistake of the compiler or the runtime: it ends the process, also in a worker. */
static void die(const char *message) {
    /* Keep the output printed before the failure: abort does not flush stdio. */
    fflush(stdout);
    fputs(message, stderr);
    fputc('\n', stderr);
    fflush(stderr);
    abort();
}

static sigil_task *task_alloc(void *env, sigil_task_release_fn release_env, sigil_task_release_fn release_result) {
    sigil_task *task = calloc(1, sizeof(*task));
    if (task == NULL) sigil_abort_oom();
    task->refcount = 1;
    task->state = SIGIL_TASK_COLD;
    task->env = env;
    task->release_env = release_env;
    task->release_result = release_result;
    return task;
}

sigil_task *sigil_task_new(sigil_task_body body, void *env, sigil_task_release_fn release_env,
                           sigil_task_release_fn release_result) {
    if (body == NULL) abort();
    sigil_task *task = task_alloc(env, release_env, release_result);
    task->body = body;
    return task;
}

sigil_task *sigil_task_new_native(sigil_task_native_start start, sigil_task_native_cancel cancel, void *env,
                                  sigil_task_release_fn release_env, sigil_task_release_fn release_result) {
    if (start == NULL || cancel == NULL) abort();
    sigil_task *task = task_alloc(env, release_env, release_result);
    task->start = start;
    task->stop = cancel;
    return task;
}

void sigil_task_set_eager(sigil_task *task) {
    task->eager = 1;
}

static void release_env(sigil_task *task) {
    void *env = task->env;
    task->env = NULL;
    if (env != NULL && task->release_env != NULL) task->release_env(env);
}

void sigil_task_retain(sigil_task *task) {
    if (task != NULL) ++task->refcount;
}

void sigil_task_release(sigil_task *task) {
    if (sigil_release_tracer != NULL) return;
    if (task == NULL) return;
    if (--task->refcount != 0) {
        /* Only the executor still holds a Task that a cancelled await started. Nobody can see it finish,
         * and left alone it would go on with work nobody wants, delay the exit, or take the input meant
         * for another reader. */
        uint8_t pending = task->state == SIGIL_TASK_READY || task->state == SIGIL_TASK_WAITING;
        if (task->refcount == 1 && !task->spawned && pending && task->waiters_head == NULL) {
            sigil_task_cancel(task);
        }
        return;
    }
    /* Started Tasks hold a reference until they finish, so this one is cold or finished. */
    if (task->test != NULL) sigil_test_context_free(task->test);
    release_env(task);
    if (task->result != NULL && task->release_result != NULL) task->release_result(task->result);
    free(task);
}

uint8_t sigil_task_was_received(const sigil_task *task) {
    return task->received;
}

uint8_t sigil_task_status(const sigil_task *task) {
    return task->state;
}

static void make_ready(sigil_task *task) {
    task->state = SIGIL_TASK_READY;
    if (task->cancel_requested) ++executor.cancelled_ready;
    task->ready_next = NULL;
    if (executor.ready_tail == NULL) {
        executor.ready_head = task;
    } else {
        executor.ready_tail->ready_next = task;
    }
    executor.ready_tail = task;
}

static sigil_task_scope *current_scope(void) {
    sigil_task *task = executor.current;
    if (task == NULL) return &executor.root;
    return task->scope != NULL ? task->scope : task->owner;
}

static void start_native(sigil_task *task) {
    task->state = SIGIL_TASK_WAITING;
    ++executor.native_pending;
    task->start(task, task->env);
}

static void start(sigil_task *task) {
    if (!executor.active) die("spawn requires an active async executor");
    sigil_task_scope *scope = current_scope();
    /* Cleanup belongs to no group: cancelling one must not reach it. */
    if (executor.current != NULL && executor.current->shield > 0 && executor.current->scope == NULL) {
        scope = &executor.detached;
    }
    /* A Task that the program spawns from a cleanup runs like any other: the executor waits for it. */
    if (task->spawned && scope == &executor.detached) scope = &executor.root;
    if (sigil_test_context_clone != NULL && task->test == NULL) {
        task->test = sigil_test_context_clone(sigil_test_slot != NULL ? *sigil_test_slot : sigil_test_root);
    }
    task->owner = scope;
    task->body_owned = executor.unwinder == NULL && executor.current != NULL && executor.current->body_owned;
    task->member_next = scope->members;
    if (scope->members != NULL) scope->members->member_prev = task;
    scope->members = task;
    ++scope->live;
    ++task->refcount; /* held by the executor until the Task finishes */
    if (task->eager && !scope->cancelling) {
        start_native(task);
    } else {
        make_ready(task);
    }
    /* A member spawning while it unwinds must not keep a cancelling join waiting. */
    if (scope->cancelling) sigil_task_cancel(task);
}

static void unlink_waiter(sigil_task *task) {
    sigil_task *target = task->awaited;
    if (task->wait_prev != NULL) {
        task->wait_prev->wait_next = task->wait_next;
    } else {
        target->waiters_head = task->wait_next;
    }
    if (task->wait_next != NULL) {
        task->wait_next->wait_prev = task->wait_prev;
    } else {
        target->waiters_tail = task->wait_prev;
    }
    task->awaited = NULL;
    task->wait_prev = task->wait_next = NULL;
}

static void leave_scope(sigil_task *task) {
    sigil_task_scope *scope = task->owner;
    if (task->member_prev != NULL) {
        task->member_prev->member_next = task->member_next;
    } else {
        scope->members = task->member_next;
    }
    if (task->member_next != NULL) task->member_next->member_prev = task->member_prev;
    task->owner = NULL;
    task->member_prev = task->member_next = NULL;
    if (--scope->live == 0 && scope->closer != NULL) {
        sigil_task *closer = scope->closer;
        scope->closer = NULL;
        closer->joining = NULL;
        make_ready(closer);
    }
}

/* Settle a started Task: wake its awaiters, leave its scope and drop the executor's reference. */
static void finish(sigil_task *task, uint8_t state) {
    if (task->state == SIGIL_TASK_DONE || task->state == SIGIL_TASK_CANCELLED) die("task finished twice");
    if (task->scope != NULL) die("task finished with an open join scope");
    task->state = state;
    if (state == SIGIL_TASK_CANCELLED && task->result != NULL) {
        void *result = task->result;
        task->result = NULL;
        if (task->release_result != NULL) task->release_result(result);
    }
    sigil_fiber_free(task->fiber);
    task->fiber = NULL;
    release_env(task);
    while (task->waiters_head != NULL) {
        sigil_task *waiter = task->waiters_head;
        unlink_waiter(waiter);
        if (state == SIGIL_TASK_CANCELLED && !waiter->settling) waiter->cancel_requested = 1;
        make_ready(waiter);
    }
    leave_scope(task);
    sigil_task_release(task);
}

static void task_entry(void *argument) {
    sigil_task *task = argument;
    task->result = task->body(task->env);
}

static void run(sigil_task *task) {
    if (task->cancel_requested) --executor.cancelled_ready;
    if (task->held) return;
    /* After a failed assertion, the body of the test does not run on: its resources are being released. */
    if (executor.unwinder != NULL && task->body_owned && task != executor.unwinder) return;
    if (task->start != NULL) {
        if (task->cancel_requested) {
            finish(task, SIGIL_TASK_CANCELLED);
            return;
        }
        start_native(task);
        return;
    }
    if (task->fiber == NULL) {
        /* Cancelled before it ever ran: there is nothing to unwind. */
        if (task->cancel_requested) {
            task->cancel_delivered = 1;
            finish(task, SIGIL_TASK_CANCELLED);
            return;
        }
        task->fiber = sigil_fiber_new(task_entry, task);
    }
    task->state = SIGIL_TASK_RUNNING;
    executor.current = task;
    void **slot = sigil_test_slot;
    sigil_test_slot = &task->test;
    sigil_fiber_resume(task->fiber);
    sigil_test_slot = slot;
    executor.current = NULL;
    if (sigil_fiber_is_finished(task->fiber)) {
        finish(task, task->cancel_delivered ? SIGIL_TASK_CANCELLED : SIGIL_TASK_DONE);
    }
}

static uint8_t cancel_due(const sigil_task *task) {
    return task->cancel_requested && task->shield == 0;
}

static sigil_task *running_task(const char *operation) {
    sigil_task *task = executor.current;
    if (task == NULL || sigil_fiber_current() != task->fiber) die(operation);
    return task;
}

static uint8_t deliver_cancel(sigil_task *task) {
    task->cancel_delivered = 1;
    return 1;
}

void sigil_task_spawn(sigil_task *task) {
    task->spawned = 1;
    if (task->state == SIGIL_TASK_COLD) start(task);
}

static uint8_t has_ended(const sigil_task *task) {
    return task->state == SIGIL_TASK_DONE || task->state == SIGIL_TASK_CANCELLED;
}

static void park_on(sigil_task *self, sigil_task *task) {
    self->state = SIGIL_TASK_WAITING;
    self->awaited = task;
    self->wait_prev = task->waiters_tail;
    if (task->waiters_tail != NULL) {
        task->waiters_tail->wait_next = self;
    } else {
        task->waiters_head = self;
    }
    task->waiters_tail = self;
    sigil_fiber_suspend();
}

uint8_t sigil_task_settle(sigil_task *task) {
    sigil_task *self = running_task("wait outside a running task");
    if (cancel_due(self)) return 1;
    if (task->state == SIGIL_TASK_COLD) start(task);
    sigil_task_retain(task);
    if (!has_ended(task)) {
        self->settling = 1;
        park_on(self, task);
        self->settling = 0;
    }
    sigil_task_release(task);
    return cancel_due(self);
}

uint8_t sigil_task_await(sigil_task *task, void **result) {
    sigil_task *self = running_task("await outside a running task");
    if (cancel_due(self)) return deliver_cancel(self);
    if (task->state == SIGIL_TASK_COLD) start(task);
    /* The caller's pointer may be borrowed and released by another Task while this one waits. */
    sigil_task_retain(task);
    if (!has_ended(task)) {
        park_on(self, task);
    } else if (task->eager) {
        /* It may have finished inside the start above. Suspend anyway, so a loop that retries such an
         * operation lets other Tasks and the event loop run. */
        make_ready(self);
        sigil_fiber_suspend();
    }
    uint8_t cancelled = cancel_due(self) || task->state == SIGIL_TASK_CANCELLED;
    if (!cancelled) {
        *result = task->result;
        task->received = 1;
    }
    sigil_task_release(task);
    if (!cancelled) return 0;
    self->cancel_requested = 1;
    return deliver_cancel(self);
}

/* The barrier of a resource scope (SEP-123): start the work and return only when it has ended. A cancel of this Task
 * cancels the work first, and is delivered later. */
void sigil_task_drain(sigil_task *work) {
    sigil_task *self = running_task("wait outside a running task");
    uint8_t shielded = self->shield > 0;
    sigil_task_retain(work);
    if (work->state == SIGIL_TASK_COLD) {
        /* Work that never ran owes nothing. */
        if (cancel_due(self)) sigil_task_cancel(work);
        else start(work);
    }
    uint8_t cancelled = 0;
    while (!has_ended(work)) {
        if (cancel_due(self)) {
            cancelled = 1;
            sigil_task_cancel(work);
            ++self->shield;
            continue;
        }
        self->settling = 1;
        park_on(self, work);
        self->settling = 0;
    }
    if (cancelled) --self->shield;
    if (shielded && work->state == SIGIL_TASK_CANCELLED) executor.cut_release = 1;
    sigil_task_release(work);
}

void sigil_task_shield_begin(void) {
    ++running_task("cleanup outside a running task")->shield;
}

void sigil_task_shield_end(void) {
    sigil_task *self = running_task("cleanup outside a running task");
    if (self->shield == 0) die("cleanup regions closed out of order");
    --self->shield;
}

uint8_t sigil_task_cancel_requested(void) {
    return running_task("cleanup outside a running task")->cancel_requested;
}

uint8_t sigil_task_interrupted(const sigil_task *task) {
    return task->state == SIGIL_TASK_CANCELLED;
}

/* The await of a provider setup (SEP-123). A cancel that arrives while the acquisition is in flight cancels it and
 * waits for it to end. An acquisition that ended with a value hands it over, so that the scope can register its
 * release; the cancel stays requested and is delivered at the next suspension. */
uint8_t sigil_task_acquire(sigil_task *task, void **result) {
    sigil_task *self = running_task("await outside a running task");
    if (cancel_due(self)) return deliver_cancel(self);
    if (task->state == SIGIL_TASK_COLD) start(task);
    sigil_task_retain(task);
    uint8_t cancelled = 0;
    uint8_t waited = 0;
    while (!has_ended(task)) {
        if (cancel_due(self)) {
            /* A shared target goes on for its other holders, and hands nothing over to this Task. */
            if (task->spawned || task->waiters_head != NULL) {
                sigil_task_release(task);
                return deliver_cancel(self);
            }
            cancelled = 1;
            sigil_task_cancel(task);
            ++self->shield;
            continue;
        }
        waited = 1;
        self->settling = 1;
        park_on(self, task);
        self->settling = 0;
    }
    if (!waited && task->eager) {
        make_ready(self);
        sigil_fiber_suspend();
    }
    if (cancelled) --self->shield;
    if (task->state == SIGIL_TASK_CANCELLED) {
        sigil_task_release(task);
        self->cancel_requested = 1;
        return deliver_cancel(self);
    }
    *result = task->result;
    task->received = 1;
    sigil_task_release(task);
    return 0;
}

void sigil_task_cancel(sigil_task *task) {
    if (task->state == SIGIL_TASK_DONE || task->state == SIGIL_TASK_CANCELLED || task->cancel_requested) return;
    if (task->state == SIGIL_TASK_COLD) {
        task->state = SIGIL_TASK_CANCELLED;
        release_env(task);
        return;
    }
    task->cancel_requested = 1;
    if (task->state == SIGIL_TASK_READY) ++executor.cancelled_ready;
    if (task->shield > 0) return; /* delivered after the cleanup */
    if (task->state != SIGIL_TASK_WAITING) return; /* delivered when it next suspends or resumes */
    if (task->start != NULL) {
        --executor.native_pending;
        task->stop(task->env);
        finish(task, SIGIL_TASK_CANCELLED);
        return;
    }
    if (task->awaited != NULL) unlink_waiter(task);
    if (task->joining != NULL) {
        task->joining->closer = NULL;
        task->joining = NULL;
    }
    make_ready(task);
}

void sigil_task_complete(sigil_task *task, void *result) {
    if (task->start == NULL || task->state != SIGIL_TASK_WAITING) die("native task completed twice");
    --executor.native_pending;
    task->result = result;
    finish(task, SIGIL_TASK_DONE);
}

static void cancel_members(sigil_task_scope *scope) {
    scope->cancelling = 1;
    sigil_task *member = scope->members;
    while (member != NULL) {
        /* Cancelling a native member finishes it and unlinks it from the scope. */
        sigil_task *next = member->member_next;
        sigil_task_cancel(member);
        member = next;
    }
}

/* A cancelled member can leave the scope at once, so the count comes first. */
static uint64_t count_work(const sigil_task_scope *scope) {
    uint64_t count = 0;
    for (const sigil_task *member = scope->members; member != NULL; member = member->member_next) {
        /* A timer that nobody waits for, as that of a time limit, is no work. */
        uint8_t is_timer = member->start != NULL && member->release_result == NULL;
        if (member == executor.main || (member->spawned && !is_timer)) ++count;
        for (const sigil_task_scope *inner = member->scope; inner != NULL; inner = inner->parent) {
            count += count_work(inner);
        }
    }
    return count;
}

/* The started Tasks of a scope and of those inside it. */
static void visit_members(const sigil_task_scope *scope, void (*visit)(sigil_task *task)) {
    for (sigil_task *member = scope->members; member != NULL; member = member->member_next) {
        for (const sigil_task_scope *inner = member->scope; inner != NULL; inner = inner->parent) {
            visit_members(inner, visit);
        }
        visit(member);
    }
}

static void forget_wait(sigil_task *task) {
    if (task->start == NULL || task->state != SIGIL_TASK_WAITING) return;
    task->state = SIGIL_TASK_CANCELLED;
    task->stop(task->env);
}

void sigil_task_forget_waits(void) {
    visit_members(&executor.root, forget_wait);
}

static void discard_stack(sigil_task *task) {
    if (task->fiber != NULL) sigil_fiber_discard(task->fiber);
    task->fiber = NULL;
}

void sigil_task_discard_stacks(void) {
    visit_members(&executor.root, discard_stack);
}

uint64_t sigil_task_cancel_all(void) {
    uint64_t count = count_work(&executor.root);
    cancel_members(&executor.root);
    return count;
}

void sigil_task_cancel_root(void) {
    if (executor.main->state == SIGIL_TASK_DONE) {
        cancel_members(&executor.root);
    } else {
        sigil_task_cancel(executor.main);
    }
}

/* Workers set it, too. */
static atomic_uchar program_failed;

void sigil_task_fail_program(void) {
    atomic_store(&program_failed, 1);
}

uint8_t sigil_task_program_failed(void) {
    return atomic_load(&program_failed);
}

int32_t sigil_task_exit_status(int32_t status) {
    return status == 0 && sigil_task_program_failed() ? 1 : status;
}

sigil_task_scope *sigil_task_scope_open(void) {
    sigil_task *self = running_task("join scope outside a running task");
    sigil_task_scope *scope = calloc(1, sizeof(*scope));
    if (scope == NULL) sigil_abort_oom();
    scope->parent = self->scope;
    self->scope = scope;
    return scope;
}

uint8_t sigil_task_scope_close(sigil_task_scope *scope, uint8_t cancel_children) {
    sigil_task *self = running_task("join scope outside a running task");
    if (self->scope != scope) die("join scopes closed out of order");
    uint8_t cancelled_members = cancel_children;
    uint8_t suspended = 0;
    if (cancel_children) cancel_members(scope);
    while (scope->live > 0) {
        if (cancel_due(self) && !cancelled_members) {
            cancelled_members = 1;
            cancel_members(scope);
            continue;
        }
        suspended = 1;
        self->state = SIGIL_TASK_WAITING;
        self->joining = scope;
        scope->closer = self;
        sigil_fiber_suspend();
    }
    self->scope = scope->parent;
    free(scope);
    return suspended && cancel_due(self) ? deliver_cancel(self) : 0;
}

/* The scopes of a test (SEP-122). The body owns the Tasks that it starts, which are cancelled and drained before
 * the releases. */
void sigil_test_scope_own(void) {
    running_task("test body outside a running task")->body_owned = 1;
}

int64_t sigil_test_scope_tasks_open(void) {
    return (int64_t)(intptr_t)sigil_task_scope_open();
}

void sigil_test_scope_tasks_close(int64_t scope) {
    sigil_task_scope_close((sigil_task_scope *)(intptr_t)scope, 1);
}

void sigil_task_run_group(sigil_task *work, uint8_t fallible) {
    sigil_task *self = running_task("group outside a running task");
    sigil_task_scope *scope = sigil_task_scope_open();
    if (sigil_task_settle(work)) {
        sigil_task_cancel(work);
        sigil_task_scope_close(scope, 1);
        /* Work that started elsewhere is no member of the scope, so its cleanup needs a wait of its own. */
        if (!has_ended(work)) {
            self->settling = 1;
            park_on(self, work);
            self->settling = 0;
        }
        return;
    }
    /* The tag of a Result comes first in its box. */
    uint8_t failed = work->state == SIGIL_TASK_CANCELLED || (fallible && *(const uint8_t *)work->result == 0);
    sigil_task_scope_close(scope, failed);
}

void sigil_task_set_wait_backend(void (*poll)(uint8_t block), void (*shutdown)(void)) {
    executor.poll = poll;
    executor.shutdown = shutdown;
}

/* Run each Task that is ready now once, so a busy queue cannot starve the wait backend. */
static void run_ready_round(void) {
    sigil_task *last = executor.ready_tail;
    while (executor.ready_head != NULL) {
        sigil_task *task = executor.ready_head;
        executor.ready_head = task->ready_next;
        if (executor.ready_head == NULL) executor.ready_tail = NULL;
        task->ready_next = NULL;
        uint8_t final = task == last;
        run(task);
        if (final) break;
    }
}

/* Whether `task` can only go on after a held one: it awaits it, or it has a scope to join that holds one. */
static int waits_for_held(const sigil_task *task) {
    if (task->awaited != NULL && task->awaited->held) return 1;
    for (const sigil_task_scope *scope = task->scope; scope != NULL; scope = scope->parent) {
        for (const sigil_task *member = scope->members; member != NULL; member = member->member_next) {
            if (member->held) return 1;
        }
    }
    return 0;
}

/* The first started Task of a scope, or of one inside it, that `wanted` accepts. */
static sigil_task *find_task(const sigil_task_scope *scope, int (*wanted)(const sigil_task *task)) {
    for (sigil_task *member = scope->members; member != NULL; member = member->member_next) {
        if (wanted(member)) return member;
        for (const sigil_task_scope *inner = member->scope; inner != NULL; inner = inner->parent) {
            sigil_task *found = find_task(inner, wanted);
            if (found != NULL) return found;
        }
    }
    return NULL;
}

static int newly_held(const sigil_task *task) {
    return !task->held && waits_for_held(task);
}

static int to_cancel(const sigil_task *task) {
    return !task->held && !task->cancel_requested;
}

static int unfinished(const sigil_task *task) {
    return !task->held;
}

static int still_held(const sigil_task *task) {
    return task->held && task != executor.current;
}

/* After the `finally` blocks of the failing Task: it ends as a cancelled one for those that wait for it, so that
 * they unwind too, each after what it waits for. A scope that it was a member of is cancelled with it. The Task
 * itself never resumes another way: the process stops when its caller is done. */
static void end_failing_task(sigil_task *self, void (*cut)(void)) {
    sigil_task *unwinder = executor.unwinder;
    executor.unwinder = NULL;
    executor.cut_release = 0;
    sigil_task *found;
    while ((found = find_task(&executor.root, still_held)) != NULL) found->held = 0;
    self->held = 0;
    self->state = SIGIL_TASK_CANCELLED;
    while (self->waiters_head != NULL) {
        sigil_task *next = self->waiters_head;
        unlink_waiter(next);
        next->cancel_requested = 1;
        make_ready(next);
    }
    if (self->owner != NULL) {
        if (self->owner->closer != NULL) self->owner->closer->cancel_requested = 1;
        leave_scope(self);
    }
    for (;;) {
        if (executor.ready_head != NULL) {
            run_ready_round();
            executor.current = self;
        } else if (executor.native_pending > 0 && executor.poll != NULL) {
            executor.poll(1);
        } else {
            break;
        }
    }
    executor.unwinder = unwinder;
    if (executor.cut_release) cut();
}

/* A failed assertion of a test (SEP-122): cancel the Tasks of the test, except the failing one and those that wait
 * for it, and run them until they end, so that their cleanups run. The failing code can be in a generator, on a fiber
 * of its own, so this runs the executor from where it is. A cleanup that fails an assertion comes back here: its Task
 * is held too, and the others still end. `report` records that they cannot end. With `ending`, the failing Task
 * ends for those that wait for it, and `report` records a release that they could not finish. */
void sigil_test_tasks_drain(void (*report)(void), uint8_t ending) {
    sigil_task *self = executor.current;
    if (self == NULL) return;
    if (ending) {
        end_failing_task(self, report);
        return;
    }
    self->held = 1;
    sigil_task *found;
    while ((found = find_task(&executor.root, newly_held)) != NULL) found->held = 1;
    /* A cancel can end Tasks and change the lists, so each search starts again. */
    if (!executor.draining) {
        executor.draining = 1;
        while ((found = find_task(&executor.root, to_cancel)) != NULL) sigil_task_cancel(found);
    }
    while (find_task(&executor.root, unfinished) != NULL || find_task(&executor.detached, unfinished) != NULL) {
        if (executor.ready_head != NULL) {
            run_ready_round();
            executor.current = self;
        } else if (executor.native_pending > 0 && executor.poll != NULL) {
            executor.poll(1);
        } else {
            report();
            break;
        }
    }
    executor.unwinder = self;
}

/* The asynchronous release of a scope, run from a failed assertion. The failing code can be in a generator, on a
 * fiber of its own, so this does not suspend: it runs the executor from where it is until the release has ended. */
void sigil_test_scope_release_task(void *target, void *environment) {
    sigil_task *self = executor.current;
    if (self == NULL) die("release outside a running task");
    executor.unwinder = self;
    sigil_task *work = ((sigil_task * (*)(void *, void *, void *)) target)(environment, NULL, NULL);
    /* The release belongs to no group, whose cancel would reach it. */
    sigil_task_scope *group = self->scope;
    self->scope = NULL;
    ++self->shield;
    if (work->state == SIGIL_TASK_COLD) start(work);
    --self->shield;
    self->scope = group;
    while (!has_ended(work)) {
        if (executor.ready_head != NULL) {
            run_ready_round();
            executor.current = self;
        } else if (executor.native_pending > 0 && executor.poll != NULL) {
            executor.poll(1);
        } else {
            break;
        }
    }
    /* A release that waits for a Task of the test cannot end, or ends with that Task, which was cancelled. */
    if (!has_ended(work) || work->state == SIGIL_TASK_CANCELLED) {
        sigil_report("cleanup did not complete: the release waits for a Task of the test");
        sigil_stop(SIGIL_ABORT);
    }
    sigil_task_release(work);
}

uint8_t sigil_task_root_runs(void) {
    return executor.active;
}

uint8_t sigil_task_run_root(sigil_task *main, void **result) {
    if (executor.active || main->state != SIGIL_TASK_COLD) abort();
    executor.active = 1;
    executor.root = (sigil_task_scope){0};
    executor.main = main;
    start(main);
    uint8_t cancelled_children = 0;
    enum { ROUNDS_FOR_EACH_POLL = 16 };
    uint32_t rounds = 0;
    for (;;) {
        run_ready_round();
        if (main->state == SIGIL_TASK_CANCELLED && !cancelled_children) {
            cancelled_children = 1;
            cancel_members(&executor.root);
            continue;
        }
        if (executor.root.live == 0) break;
        /* Unwinding stops the native waits a cancelled Task started. Polling first could hand them
         * something, such as an input line, that nobody would receive. */
        if (executor.cancelled_ready > 0) continue;
        if (executor.native_pending > 0) {
            if (executor.poll == NULL) die("native task without a wait backend");
            /* A look at the system costs more than most rounds, and most await a Task that needs no event. */
            if (executor.ready_head == NULL) {
                /* The wait can be long, and print keeps its text in a buffer when a pipe or a file takes it. */
                fflush(stdout);
                executor.poll(1);
            } else if (++rounds % ROUNDS_FOR_EACH_POLL == 0) {
                executor.poll(0);
            }
        } else if (executor.ready_head != NULL) {
            /* Channels that never make a Task wait would keep a worker away from its loop. */
            if (sigil_workers != NULL && sigil_workers->cancel_waits()) executor.poll(0);
        } else {
            sigil_report("deadlock: all tasks are waiting");
            sigil_stop(SIGIL_ABORT);
        }
    }
    if (executor.shutdown != NULL) executor.shutdown();
    executor.poll = NULL;
    executor.shutdown = NULL;
    executor.active = 0;
    if (main->state == SIGIL_TASK_CANCELLED) return 1;
    *result = main->result;
    return 0;
}

uint8_t sigil_task_run_main(sigil_task *main, void **result) {
    if (sigil_task_run_root(main, result) == 0) return 0;
    if (!sigil_task_program_failed()) fputs("cancelled\n", stderr);
    /* The process waits for its workers when it exits. */
    if (sigil_workers != NULL) sigil_workers->cancel();
    return 1;
}
