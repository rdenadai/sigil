#ifndef SIGIL_REPLY_H
#define SIGIL_REPLY_H

#include "../std/results.h"

/* The Result that a Task of std.concurrent.worker gives: where its parts are, and how to release it. */
typedef struct {
    const sigil_type_ops *ops;
    uint64_t value_offset;
    /* The value inside an Option, for recv. */
    uint64_t item_offset;
    uint64_t error_offset;
} sigil_worker_reply;

/* The function table that releases a Result stands before it. */
typedef union {
    const sigil_type_ops *ops;
    sigil_max_alignment alignment;
} sigil_reply_header;

static inline void release_reply(void *result) {
    sigil_reply_header *header = (sigil_reply_header *)result - 1;
    header->ops->release(result);
    free(header);
}

static inline uint8_t *new_reply(const sigil_worker_reply *reply, uint8_t ok) {
    sigil_reply_header *header = allocate(sizeof(*header) + (size_t)reply->ops->size);
    header->ops = reply->ops;
    uint8_t *result = (uint8_t *)(header + 1);
    *result = ok;
    return result;
}

static inline void *failed_reply(const sigil_worker_reply *reply, cause why, const char *message) {
    uint8_t *result = new_reply(reply, 0);
    std_error error = new_error(why, text(message));
    memcpy(result + reply->error_offset, &error, sizeof(error));
    return result;
}

#endif
