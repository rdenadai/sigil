"""C helpers shared by the Task executor harnesses."""

PRELUDE = r"""
#define _DEFAULT_SOURCE
#include "tasks/tasks.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    const char *name;
    int value;
} job;

static char trace[1024];
static int env_releases, result_releases;

static void note(const char *text) {
    strcat(trace, text);
    strcat(trace, " ");
}

static void release_env(void *env) {
    (void)env;
    ++env_releases;
}

static void release_result(void *result) {
    ++result_releases;
    free(result);
}

static int *boxed(int value) {
    int *box = malloc(sizeof(*box));
    assert(box != NULL);
    *box = value;
    return box;
}

static sigil_task *task(sigil_task_body body, job *env) {
    return sigil_task_new(body, env, release_env, release_result);
}

static void *noop(void *env) {
    (void)env;
    return NULL;
}

/* Suspend once by awaiting a fresh Task: every Task queued before it runs first. */
static uint8_t yield_now(void) {
    sigil_task *fresh = sigil_task_new(noop, NULL, NULL, NULL);
    void *unused;
    uint8_t cancelled = sigil_task_await(fresh, &unused);
    sigil_task_release(fresh);
    return cancelled;
}

static void *named(void *env) {
    job *self = env;
    note(self->name);
    return boxed(self->value);
}

/* Yield `value` times, then note its name; notes `<name>-unwound` when cancelled. */
static void *slow(void *env) {
    job *self = env;
    char text[64];
    for (int step = 0; step < self->value; ++step) {
        if (yield_now()) {
            snprintf(text, sizeof(text), "%s-unwound", self->name);
            note(text);
            return NULL;
        }
    }
    note(self->name);
    return boxed(self->value);
}

static int run_main(sigil_task_body body) {
    sigil_task *main_task = sigil_task_new(body, NULL, NULL, release_result);
    void *result = NULL;
    uint8_t cancelled = sigil_task_run_main(main_task, &result);
    printf("%s| %s %d", trace, cancelled ? "cancelled" : "done", result == NULL ? -1 : *(int *)result);
    sigil_task_release(main_task);
    printf(" env=%d results=%d\n", env_releases, result_releases);
    return 0;
}
"""
