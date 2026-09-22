#include "runtime_internal.h"
#include <stdlib.h>

struct SigilIterator {
    void *source;
    const sigil_type_ops *ops;
    uint64_t (*length)(const void *source);
    uint8_t (*get)(const void *source, uint64_t index, void *destination);
    void (*retain_source)(void *source);
    void (*release_source)(void *source);
    uint8_t range;
    uint8_t map;
    uint8_t adapter;
    uint8_t adapter_error;
    uint64_t map_key_offset;
    uint64_t map_value_offset;
    int32_t current;
    int32_t stop;
    int32_t step;
    uint8_t inclusive;
    uint8_t done;
    uint64_t index;
    uint64_t refcount;
};

static uint8_t iterator_error;

void *sigil_pipeline_error(void) {
    return &iterator_error;
}

static void *sigil_iterator_new(
    void *source,
    const sigil_type_ops *ops,
    uint64_t (*length)(const void *),
    uint8_t (*get)(const void *, uint64_t, void *),
    void (*retain_source)(void *),
    void (*release_source)(void *)
) {
    struct SigilIterator *iterator = malloc(sizeof(*iterator));
    if (iterator == NULL) {
        return NULL;
    }
    retain_source(source);
    iterator->source = source;
    iterator->ops = ops;
    iterator->length = length;
    iterator->get = get;
    iterator->retain_source = retain_source;
    iterator->release_source = release_source;
    iterator->range = 0;
    iterator->map = 0;
    iterator->adapter = 0;
    iterator->adapter_error = 0;
    iterator->done = 0;
    iterator->index = 0;
    iterator->refcount = 1;
    return iterator;
}

void *sigil_range_iterator_new(int32_t start, int32_t stop, int32_t step, uint8_t inclusive) {
    struct SigilIterator *iterator = malloc(sizeof(*iterator));
    if (iterator == NULL) return NULL;
    iterator->source = NULL;
    iterator->ops = NULL;
    iterator->length = NULL;
    iterator->get = NULL;
    iterator->retain_source = NULL;
    iterator->release_source = NULL;
    iterator->range = 1;
    iterator->current = start;
    iterator->stop = stop;
    iterator->step = step;
    iterator->inclusive = inclusive;
    iterator->done = 0;
    iterator->index = 0;
    iterator->refcount = 1;
    return iterator;
}

static uint64_t tuple_length(const void *source) { return sigil_tuple_len((const sigil_tuple *)source); }
static uint8_t tuple_get(const void *source, uint64_t index, void *destination) {
    return sigil_tuple_get((const sigil_tuple *)source, index, destination);
}
static void tuple_retain(void *source) { sigil_tuple_retain((sigil_tuple *)source); }
static void tuple_release(void *source) { sigil_tuple_release((sigil_tuple *)source); }
static uint64_t list_length(const void *source) { return sigil_list_len((const sigil_list *)source); }
static uint8_t list_get(const void *source, uint64_t index, void *destination) {
    return sigil_list_get((const sigil_list *)source, index, destination);
}
static void list_retain(void *source) { sigil_list_retain((sigil_list *)source); }
static void list_release(void *source) { sigil_list_release((sigil_list *)source); }
static uint64_t set_length(const void *source) { return sigil_set_len((const sigil_set *)source); }
static uint8_t set_get(const void *source, uint64_t index, void *destination) {
    return sigil_set_get((const sigil_set *)source, index, destination);
}
static void set_retain(void *source) { sigil_set_retain((sigil_set *)source); }
static void set_release(void *source) { sigil_set_release((sigil_set *)source); }

static uint64_t string_length(const void *source) {
    const unsigned char *text = source;
    uint64_t length = 0;
    while (*text != 0) {
        if ((*text & 0x80) == 0) {
            text += 1;
        } else if (*text >= 0xC2 && *text <= 0xDF && (text[1] & 0xC0) == 0x80) {
            text += 2;
        } else if (*text >= 0xE0 && *text <= 0xEF && (text[1] & 0xC0) == 0x80 &&
                   (text[2] & 0xC0) == 0x80) {
            text += 3;
        } else if (*text >= 0xF0 && *text <= 0xF4 && (text[1] & 0xC0) == 0x80 &&
                   (text[2] & 0xC0) == 0x80 && (text[3] & 0xC0) == 0x80) {
            text += 4;
        } else {
            text += 1;
        }
        length += 1;
    }
    return length;
}

static uint32_t string_codepoint(const unsigned char **cursor) {
    const unsigned char *text = *cursor;
    uint32_t value;
    if ((*text & 0x80) == 0) {
        value = *text;
        *cursor += 1;
    } else if (*text >= 0xC2 && *text <= 0xDF && (text[1] & 0xC0) == 0x80) {
        value = ((uint32_t)(text[0] & 0x1F) << 6) | (text[1] & 0x3F);
        *cursor += 2;
    } else if (*text >= 0xE0 && *text <= 0xEF && (text[1] & 0xC0) == 0x80 &&
               (text[2] & 0xC0) == 0x80) {
        value = ((uint32_t)(text[0] & 0x0F) << 12) | ((uint32_t)(text[1] & 0x3F) << 6) | (text[2] & 0x3F);
        *cursor += 3;
    } else if (*text >= 0xF0 && *text <= 0xF4 && (text[1] & 0xC0) == 0x80 &&
               (text[2] & 0xC0) == 0x80 && (text[3] & 0xC0) == 0x80) {
        value = ((uint32_t)(text[0] & 0x07) << 18) | ((uint32_t)(text[1] & 0x3F) << 12)
            | ((uint32_t)(text[2] & 0x3F) << 6) | (text[3] & 0x3F);
        *cursor += 4;
    } else {
        value = 0xFFFD;
        *cursor += 1;
    }
    return value;
}

static uint8_t string_get(const void *source, uint64_t index, void *destination) {
    const unsigned char *cursor = source;
    for (uint64_t current = 0; current < index; ++current) string_codepoint(&cursor);
    *(uint32_t *)destination = string_codepoint(&cursor);
    return 1;
}

static void string_retain(void *source) { (void)source; }
static void string_release(void *source) { (void)source; }

void *sigil_tuple_iterator_new(sigil_tuple *tuple, const sigil_type_ops *ops) {
    return sigil_iterator_new(
        tuple,
        ops,
        tuple_length,
        tuple_get,
        tuple_retain,
        tuple_release
    );
}

void *sigil_list_iterator_new(sigil_list *list, const sigil_type_ops *ops) {
    return sigil_iterator_new(
        list,
        ops,
        list_length,
        list_get,
        list_retain,
        list_release
    );
}

void *sigil_set_iterator_new(sigil_set *set, const sigil_type_ops *ops) {
    return sigil_iterator_new(
        set,
        ops,
        set_length,
        set_get,
        set_retain,
        set_release
    );
}

void *sigil_string_iterator_new(char *string, const sigil_type_ops *ops) {
    return sigil_iterator_new(string, ops, string_length, string_get, string_retain, string_release);
}

void *sigil_map_iterator_new(sigil_map *map, const sigil_type_ops *ops, uint64_t key_offset, uint64_t value_offset) {
    struct SigilIterator *iterator = sigil_iterator_new(
        map,
        ops,
        NULL,
        NULL,
        (void (*)(void *))sigil_map_retain,
        (void (*)(void *))sigil_map_release
    );
    if (iterator != NULL) {
        iterator->map = 1;
        iterator->map_key_offset = key_offset;
        iterator->map_value_offset = value_offset;
    }
    return iterator;
}

struct SigilAdapterSource {
    void *upstream;
    const sigil_type_ops *ops;
    uint64_t remaining;
    uint64_t value_size;
    uint8_t skip;
    uint8_t callback_mode;
    void *callback;
    void *callback_target;
    void *environment;
    const sigil_type_ops *output_ops;
};

static void adapter_retain(void *source) {
    struct SigilAdapterSource *adapter = source;
    sigil_iterator_retain(adapter->upstream);
}

static void adapter_release(void *source) {
    struct SigilAdapterSource *adapter = source;
    sigil_iterator_release(adapter->upstream);
    if (adapter->environment != NULL) sigil_closure_release(adapter->environment);
    free(adapter);
}

static uint8_t adapter_next(struct SigilIterator *iterator, void *output) {
    struct SigilAdapterSource *adapter = iterator->source;
    if (iterator->adapter_error != 0) return iterator->adapter_error;
    if (!adapter->callback_mode && !adapter->skip && adapter->remaining == 0) return 0;
    if (adapter->callback_mode) {
        uint8_t *input = malloc((size_t)adapter->ops->size);
        if (input == NULL) return 2;
        for (;;) {
            uint8_t status = sigil_iterator_next(adapter->upstream, input);
            if (status != 1) {
                free(input);
                if (status == 2) iterator->adapter_error = 2;
                return status;
            }
            status = ((uint8_t (*)(void *, void *, void *, void *))adapter->callback)(
                adapter->callback_target, adapter->environment, input, output
            );
            if (adapter->skip && status == 1) {
                if (adapter->ops->copy != NULL) adapter->ops->copy(output, input);
                else memcpy(output, input, (size_t)adapter->ops->size);
            }
            if (adapter->ops->release != NULL) adapter->ops->release(input);
            if (status != 0 || !adapter->skip) {
                free(input);
                if (status == 2) iterator->adapter_error = 2;
                return status;
            }
        }
    }
    if (adapter->skip) {
        uint8_t *discarded = malloc((size_t)adapter->value_size);
        if (discarded == NULL) return 2;
        while (adapter->remaining != 0) {
            uint8_t status = sigil_iterator_next(adapter->upstream, discarded);
            if (status != 1) {
                free(discarded);
                iterator->adapter_error = status == 2 ? 2 : 0;
                return status;
            }
            --adapter->remaining;
            if (adapter->ops->release != NULL) adapter->ops->release(discarded);
        }
        free(discarded);
    }
    uint8_t status = sigil_iterator_next(adapter->upstream, output);
    if (status == 2) iterator->adapter_error = 2;
    if (!adapter->skip && status == 1) --adapter->remaining;
    return status;
}

static void *sigil_adapter_new(void *source, const sigil_type_ops *ops, int64_t count, uint8_t skip) {
    struct SigilAdapterSource *adapter = malloc(sizeof(*adapter));
    if (adapter == NULL) return NULL;
    adapter->upstream = source;
    adapter->ops = ops;
    adapter->remaining = count < 0 ? 0 : (uint64_t)count;
    adapter->value_size = ops->size;
    adapter->skip = skip;
    adapter->callback_mode = 0;
    adapter->callback = NULL;
    adapter->callback_target = NULL;
    adapter->environment = NULL;
    adapter->output_ops = ops;
    sigil_iterator_retain(source);
    struct SigilIterator *iterator = malloc(sizeof(*iterator));
    if (iterator == NULL) {
        sigil_iterator_release(source);
        free(adapter);
        return NULL;
    }
    iterator->source = adapter;
    iterator->ops = ops;
    iterator->length = NULL;
    iterator->get = NULL;
    iterator->retain_source = adapter_retain;
    iterator->release_source = adapter_release;
    iterator->range = 0;
    iterator->map = 0;
    iterator->adapter = 1;
    iterator->adapter_error = count < 0 ? 2 : 0;
    iterator->index = 0;
    iterator->refcount = 1;
    return iterator;
}

static void *sigil_callback_iterator_new(void *source, const sigil_type_ops *source_ops,
                                         const sigil_type_ops *output_ops, void *callback, void *callback_target,
                                         void *environment,
                                         uint8_t filter) {
    struct SigilAdapterSource *adapter = calloc(1, sizeof(*adapter));
    if (adapter == NULL) return NULL;
    struct SigilIterator *iterator = calloc(1, sizeof(*iterator));
    if (iterator == NULL) { free(adapter); return NULL; }
    sigil_iterator_retain(source);
    sigil_closure_retain(environment);
    adapter->upstream = source;
    adapter->ops = source_ops;
    adapter->value_size = source_ops->size;
    adapter->callback_mode = 1;
    adapter->callback = callback;
    adapter->callback_target = callback_target;
    adapter->environment = environment;
    adapter->output_ops = output_ops;
    adapter->skip = filter;
    iterator->source = adapter;
    iterator->ops = output_ops;
    iterator->retain_source = adapter_retain;
    iterator->release_source = adapter_release;
    iterator->adapter = 1;
    iterator->refcount = 1;
    return iterator;
}

void *sigil_transform_iterator_new(void *source, const sigil_type_ops *source_ops, const sigil_type_ops *output_ops,
                                    void *callback, void *callback_target, void *environment) {
    return sigil_callback_iterator_new(source, source_ops, output_ops, callback, callback_target, environment, 0);
}

void *sigil_filter_iterator_new(void *source, const sigil_type_ops *ops, void *callback, void *callback_target,
                                void *environment) {
    return sigil_callback_iterator_new(source, ops, ops, callback, callback_target, environment, 1);
}

void *sigil_take_iterator_new(void *source, const sigil_type_ops *ops, int64_t count) {
    return sigil_adapter_new(source, ops, count, 0);
}

void *sigil_skip_iterator_new(void *source, const sigil_type_ops *ops, int64_t count) {
    return sigil_adapter_new(source, ops, count, 1);
}

uint8_t sigil_iterator_next(void *value, void *output) {
    struct SigilIterator *iterator = value;
    if (iterator == NULL) {
        return 2;
    }
    if (iterator->range) {
        if (iterator->step == 0) return 2;
        if (iterator->done) return 0;
        uint8_t in_bounds = iterator->step > 0
            ? (iterator->inclusive ? iterator->current <= iterator->stop : iterator->current < iterator->stop)
            : (iterator->inclusive ? iterator->current >= iterator->stop : iterator->current > iterator->stop);
        if (!in_bounds) return 0;
        *(int32_t *)output = iterator->current;
        int64_t next = (int64_t)iterator->current + iterator->step;
        if (next > INT32_MAX || next < INT32_MIN) iterator->done = 1;
        else iterator->current = (int32_t)next;
        return 1;
    }
    if (iterator->map) {
        if (iterator->index >= sigil_map_len(iterator->source)) return 0;
        sigil_map_iterator_get(iterator->source, iterator->index, output, iterator->map_key_offset,
                               iterator->map_value_offset);
        iterator->index += 1;
        return 1;
    }
    if (iterator->adapter) return adapter_next(iterator, output);
    if (iterator->index >= iterator->length(iterator->source)) {
        return 0;
    }
    iterator->get(iterator->source, iterator->index, output);
    iterator->index += 1;
    return 1;
}

void sigil_iterator_retain(void *value) {
    struct SigilIterator *iterator = value;
    if (iterator != NULL) {
        ++iterator->refcount;
    }
}

void sigil_iterator_release(void *value) {
    struct SigilIterator *iterator = value;
    if (iterator == NULL) {
        return;
    }
    if (--iterator->refcount == 0) {
        if (!iterator->range) iterator->release_source(iterator->source);
        free(iterator);
    }
}
