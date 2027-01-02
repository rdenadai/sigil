#ifndef SIGIL_TASKS_H
#define SIGIL_TASKS_H

/* Task executor for async programs (SEP-023, SEP-040).
 *
 * Internal and unstable: compiler-generated code and the runtime call these
 * functions; they are never exposed through FFI. One thread runs every Task that
 * it created: the main thread and each worker have an executor of their own.
 * Refcounts are plain, like the rest of the runtime, so no function here may
 * be called for a Task of another thread (libuv workers included).
 *
 * A Task is cold until spawned or first awaited. Started Tasks run from a FIFO
 * ready queue on their own fiber until they finish or suspend in an await or a
 * scope join. Cancellation is delivered only at those suspension points. The
 * runtime stores results opaquely: a pointer plus the release callback given
 * at creation. This header does not include uv.h: only uv_backend.c and the std natives do. */

#include <stdint.h>

typedef struct sigil_task sigil_task;
typedef struct sigil_task_scope sigil_task_scope;
typedef void (*sigil_task_release_fn)(void *value);
/* A Task body runs on the Task's fiber and returns its owned result, or NULL. */
typedef void *(*sigil_task_body)(void *env);
/* A native Task starts an operation on the loop thread and later calls sigil_task_complete. */
typedef void (*sigil_task_native_start)(sigil_task *task, void *env);
/* Stop a started native operation. It must not call sigil_task_complete, neither during the
 * stop nor afterwards: the executor finishes the Task as cancelled and traps on a second finish. */
typedef void (*sigil_task_native_cancel)(void *env);

enum {
    SIGIL_TASK_COLD,
    SIGIL_TASK_READY,
    SIGIL_TASK_RUNNING,
    SIGIL_TASK_WAITING,
    SIGIL_TASK_DONE,
    SIGIL_TASK_CANCELLED,
};

/* New cold Tasks with refcount 1. `env` is released when the Task finishes or is
 * freed while cold; the result is released with the Task. Callbacks may be NULL. */
sigil_task *sigil_task_new(sigil_task_body body, void *env, sigil_task_release_fn release_env,
                           sigil_task_release_fn release_result);
sigil_task *sigil_task_new_native(sigil_task_native_start start, sigil_task_native_cancel cancel, void *env,
                                  sigil_task_release_fn release_env, sigil_task_release_fn release_result);
/* Call the start of a cold native Task inside its spawn or first await, on the caller's fiber, instead
 * of from the ready queue. The operation then takes effect before the caller's next statement. */
void sigil_task_set_eager(sigil_task *task);
void sigil_task_retain(sigil_task *task);
/* Dropping the last handle of a pending Task that was awaited but never spawned cancels it. */
void sigil_task_release(sigil_task *task);
uint8_t sigil_task_status(const sigil_task *task);
/* Whether an await gave out the result of the Task. An awaiter that is cancelled after the Task has finished
 * does not get it. */
uint8_t sigil_task_was_received(const sigil_task *task);

/* Queue a cold Task in the current join scope; a no-op once started. */
void sigil_task_spawn(sigil_task *task);
/* From a running Task: start `task` if cold and wait for it. Returns 0 and stores the
 * borrowed result, or 1 when the current Task is cancelled and must unwind; awaiting a
 * cancelled Task cancels the awaiter. The runtime holds `task` while it waits, so the
 * caller's pointer may be borrowed; the result stays valid only while the caller holds
 * its own reference to `task`. */
uint8_t sigil_task_await(sigil_task *task, void **result);
/* Like an await that leaves the result where it is, and does not cancel the current Task when `task` is cancelled.
 * Returns 1 when the current Task itself is cancelled; its next await delivers that. */
uint8_t sigil_task_settle(sigil_task *task);
/* Idempotent; a no-op on finished Tasks. A cold Task is cancelled at once. */
void sigil_task_cancel(sigil_task *task);

/* A failed assertion of a test: cancel the other Tasks and run them to their end. */
void sigil_test_tasks_drain(void (*report)(void), uint8_t ending);

/* Cancel the root Task of this thread, which cancels the others when it has ended, or the others when it has returned. */
void sigil_task_cancel_root(void);
/* Cancel every Task of this thread, and those that they start later. Returns how many of them had not ended: the root
 * Task and those that the program spawned. */
uint64_t sigil_task_cancel_all(void);

/* Work was lost, on any thread, so a program that succeeds otherwise ends with status 1. */
void sigil_task_fail_program(void);
uint8_t sigil_task_program_failed(void);
/* The status of a program whose `async main` ended with `status`. */
int32_t sigil_task_exit_status(int32_t status);

/* Join scopes for `handle` in async code. Tasks started while a scope is the innermost
 * one of the running Task (or of the Task that started it) belong to it. Close joins them
 * and pops the scope; scopes close in LIFO order. With cancel_children, or when the closing
 * Task is cancelled while it waits, the members are cancelled first. Returns 1 when the
 * close suspended and the current Task is cancelled. */
sigil_task_scope *sigil_task_scope_open(void);
uint8_t sigil_task_scope_close(sigil_task_scope *scope, uint8_t cancel_children);

/* Wait until `work` and every Task started under it have ended, for `tasks.group`. The others are cancelled when `work`
 * ends without a value or, if it is `fallible`, with an Err; when the current Task is cancelled, `work` is too. An await
 * of `work` tells the rest. */
void sigil_task_run_group(sigil_task *work, uint8_t fallible);

void sigil_task_drain(sigil_task *work);
uint8_t sigil_task_acquire(sigil_task *task, void **result);
void sigil_task_shield_begin(void);
void sigil_task_shield_end(void);
uint8_t sigil_task_cancel_requested(void);
uint8_t sigil_task_interrupted(const sigil_task *task);

/* Run a cold Task as async main: start the executor, run until every Task started under
 * it has finished, then shut the wait backend down. Returns 0 with the borrowed main
 * result, or prints `cancelled` to stderr and returns 1. Aborts with
 * `deadlock: all tasks are waiting` when no Task can make progress. */
uint8_t sigil_task_run_main(sigil_task *main, void **result);
/* The same for the async entry of a worker, which prints nothing. */
uint8_t sigil_task_run_root(sigil_task *root, void **result);
/* A root Task runs on this thread, so its end closes the wait backend. */
uint8_t sigil_task_root_runs(void);

/* Wait backend interface, for native operations on the loop thread. */
void sigil_task_complete(sigil_task *task, void *result);
/* `poll(block)` handles pending events, waiting for one when `block` is set; `shutdown`
 * runs after async main. Both are cleared after shutdown. */
void sigil_task_set_wait_backend(void (*poll)(uint8_t block), void (*shutdown)(void));

/* libuv backend (uv_backend.c, linked only into async programs). */
struct uv_loop_s *sigil_uv_loop(void);
/* Open the loop of this thread if it has none. Return 0, or the libuv status when the system refuses. */
int sigil_uv_open(void);
/* `close_handles` runs when every Task has finished. It closes the handles that the program still holds.
 * Registering the same function again changes nothing; the runtime registers at most five. */
void sigil_uv_before_close(void (*close_handles)(void));
/* After a trap. The Tasks never go on, and nothing is released.
 *
 * First the operations that wait forget their Tasks, as for a cancellation, so that the callbacks of the loop find
 * none. Then the loop closes. A trap inside a callback leaves libuv in the middle of its work, so there
 * `sigil_uv_can_close` is 0, and the loop stays with its own descriptors. */
uint8_t sigil_uv_can_close(void);
void sigil_task_forget_waits(void);
void sigil_uv_abandon(void);
/* Free the stacks of the Tasks. */
void sigil_task_discard_stacks(void);
/* A cold native Task that completes with `result` after `milliseconds`. The Task never releases
 * `result`, so it must be static or NULL. The std layer validates the duration: values near
 * UINT64_MAX sleep almost forever. */
sigil_task *sigil_task_sleep(uint64_t milliseconds, void *result);
/* A sleep that cancels `work` when it ends. The caller cancels it before it drops `work`. */
sigil_task *sigil_task_alarm(uint64_t milliseconds, sigil_task *work);

#endif
