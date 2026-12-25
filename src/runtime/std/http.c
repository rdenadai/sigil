/* What std.http does for each byte of a message. The rest of HTTP is in src/std/http. */
#include <string.h>

#include "../lists_internal.h"
#include "../runtime_internal.h"
#include "../tasks/tasks.h"

/* The index of the next line feed from `start` on, or -1. */
int64_t sigil_http_line_end(const sigil_list *data, int64_t start) {
    if ((uint64_t)start >= data->length) return -1;
    const uint8_t *found = memchr(data->data + start, '\n', data->length - (uint64_t)start);
    return found == NULL ? -1 : found - data->data;
}

/* Add the bytes from `start` up to `end` to another list. */
void sigil_http_append_bytes(sigil_list *target, const sigil_list *source, int64_t start, int64_t end) {
    if (start < 0 || end > (int64_t)source->length || start >= end) return;
    sigil_list part = *source;
    part.data = source->data + start;
    part.length = (uint64_t)(end - start);
    if (!sigil_list_extend(target, &part)) sigil_abort_oom();
}

/* Run the work to its end. A program without async has no event loop, so each call opens its own. A handler of its
 * server already runs in a Task, which waits as in any await. */
void sigil_http_run(sigil_task *work) {
    if (sigil_task_root_runs()) {
        if (sigil_task_settle(work)) sigil_task_cancel(work);
        return;
    }
    void *result;
    sigil_task_run_root(work, &result);
}

/* A Callable without parameters */
typedef struct {
    uint8_t (*code)(void *environment);
    void *environment;
} work_to_do;

void sigil_http_call(work_to_do work) {
    work.code(work.environment);
}

/* One line on stderr. A part of it can come from a client, which must not write lines of its own. */
void sigil_http_log(const sigil_string *line) {
    flockfile(stderr);
    for (uint64_t at = 0; at < sigil_string_byte_length(line); ++at) {
        uint8_t letter = sigil_string_bytes(line)[at];
        putc_unlocked(letter < 32 || letter == 127 ? ' ' : letter, stderr);
    }
    putc_unlocked('\n', stderr);
    funlockfile(stderr);
}
