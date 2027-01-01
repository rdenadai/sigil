#include "runtime_internal.h"
#include "hash.h"
#include <stdlib.h>
#include <string.h>

struct SigilIterator {
    void *source;
    const sigil_type_ops *ops;
    uint64_t (*length)(const void *source);
    uint8_t (*get)(const void *source, uint64_t index, void *destination);
    void (*retain_source)(void *source);
    void (*release_source)(void *source);
    uint64_t (*version)(const void *source);
    sigil_iterator_pull pull;
    uint64_t captured_version;
    uint8_t range;
    uint8_t range_format;
    uint8_t map;
    uint8_t string;
    uint8_t reversed;
    uint8_t adapter;
    uint8_t adapter_error;
    uint8_t error;
    /* Without texts, a failed iterator had a source that changed. */
    sigil_pipeline_error_value failure;
    uint64_t map_key_offset;
    uint64_t map_value_offset;
    int64_t current;
    int64_t stop;
    int64_t step;
    uint8_t inclusive;
    uint8_t done;
    uint64_t index;
    uint64_t byte_offset;
    uint64_t refcount;
};

struct SigilRangeOwner {
    uint64_t refcount;
};

struct SigilRange {
    int32_t start;
    int32_t stop;
    int32_t step;
    uint8_t inclusive;
};

struct SigilRange64 {
    int64_t start;
    int64_t stop;
    int64_t step;
    uint8_t inclusive;
};

struct SigilRangeValue {
    struct SigilRangeOwner owner;
    struct SigilRange range;
};

struct SigilRangeValue64 {
    struct SigilRangeOwner owner;
    struct SigilRange64 range;
};

/* Generated code checks the step before, and knows the position. */
static SIGIL_NORETURN void stop_at_zero_step(void) {
    sigil_report("Runtime error: the step of a range is zero");
    sigil_stop(SIGIL_TRAP);
}

/* len of a range. The difference of two int64 values can need all 64 bits. */
int64_t sigil_range_length(int64_t start, int64_t stop, int64_t step, uint8_t inclusive) {
    if (step == 0) stop_at_zero_step();
    if (start == stop) return inclusive ? 1 : 0;
    if (step > 0 ? stop < start : stop > start) return 0;
    uint64_t span = step > 0 ? (uint64_t)stop - (uint64_t)start : (uint64_t)start - (uint64_t)stop;
    uint64_t stride = step > 0 ? (uint64_t)step : 0 - (uint64_t)step;
    uint64_t before_last = (inclusive ? span : span - 1) / stride;
    if (before_last >= (uint64_t)INT64_MAX) {
        sigil_report("Runtime error: the length of the range does not fit int64");
        sigil_stop(SIGIL_TRAP);
    }
    return (int64_t)before_last + 1;
}

void *sigil_range_new(int32_t start, int32_t stop, int32_t step, uint8_t inclusive) {
    if (step == 0) stop_at_zero_step();
    struct SigilRangeValue *value = malloc(sizeof(*value));
    if (value == NULL) sigil_abort_oom();
    value->owner.refcount = 1;
    value->range.start = start;
    value->range.stop = stop;
    value->range.step = step;
    value->range.inclusive = inclusive;
    return &value->range;
}

void *sigil_range_new_i64(int64_t start, int64_t stop, int64_t step, uint8_t inclusive) {
    if (step == 0) stop_at_zero_step();
    struct SigilRangeValue64 *value = malloc(sizeof(*value));
    if (value == NULL) sigil_abort_oom();
    value->owner.refcount = 1;
    value->range.start = start;
    value->range.stop = stop;
    value->range.step = step;
    value->range.inclusive = inclusive;
    return &value->range;
}

_Static_assert(offsetof(struct SigilRangeValue, range) == offsetof(struct SigilRangeValue64, range),
               "range owner offsets must match");

static struct SigilRangeOwner *sigil_range_owner(void *value) {
    return (struct SigilRangeOwner *)((uint8_t *)value - offsetof(struct SigilRangeValue, range));
}

void sigil_range_retain(void *value) {
    if (value != NULL) ++sigil_range_owner(value)->refcount;
}

void sigil_range_release(void *value) {
    if (value != NULL && --sigil_range_owner(value)->refcount == 0) free(sigil_range_owner(value));
}

/* Two ranges are equal when they are written with the same numbers, also when neither has an element. */
static uint8_t same_range(struct SigilRange64 left, struct SigilRange64 right) {
    return left.start == right.start && left.stop == right.stop && left.step == right.step
        && left.inclusive == right.inclusive;
}

static struct SigilRange64 wide_range(const void *value) {
    const struct SigilRange *range = value;
    return (struct SigilRange64){range->start, range->stop, range->step, range->inclusive};
}

static uint64_t range_hash(struct SigilRange64 range) {
    const uint64_t parts[] = {(uint64_t)range.start, (uint64_t)range.stop, (uint64_t)range.step, range.inclusive};
    uint64_t hash = 14695981039346656037ULL;
    for (size_t index = 0; index < sizeof(parts) / sizeof(*parts); ++index) {
        hash = sigil_hash_combine(hash, parts[index]);
    }
    return hash;
}

uint8_t sigil_range_equals(const void *left, const void *right) {
    return same_range(wide_range(left), wide_range(right));
}

uint8_t sigil_range_equals_i64(const void *left, const void *right) {
    return same_range(*(const struct SigilRange64 *)left, *(const struct SigilRange64 *)right);
}

uint64_t sigil_range_hash(const void *value) {
    return range_hash(wide_range(value));
}

uint64_t sigil_range_hash_i64(const void *value) {
    return range_hash(*(const struct SigilRange64 *)value);
}

static sigil_string *static_text(const char *value) {
    uint64_t length = strlen(value);
    return sigil_string_new_static((const uint8_t *)value, length, length);
}

/* The texts are ASCII and stay in the program. */
sigil_pipeline_error_value sigil_pipeline_error_new(const char *code, const char *message) {
    return (sigil_pipeline_error_value){static_text(code), static_text(message)};
}

void sigil_pipeline_error_release(sigil_pipeline_error_value *error) {
    sigil_string_release(error->code);
    sigil_string_release(error->message);
}

void sigil_pipeline_error(const void *value, sigil_pipeline_error_value *error) {
    const struct SigilIterator *iterator = value;
    if (iterator == NULL || iterator->failure.code == NULL) {
        *error = sigil_pipeline_error_new("source_mutated", "source mutated during iteration");
        return;
    }
    *error = iterator->failure;
    sigil_string_retain(error->code);
    sigil_string_retain(error->message);
}

static void *sigil_iterator_new(
    void *source,
    const sigil_type_ops *ops,
    uint64_t (*length)(const void *),
    uint8_t (*get)(const void *, uint64_t, void *),
    void (*retain_source)(void *),
    void (*release_source)(void *),
    uint64_t (*version)(const void *)
) {
    struct SigilIterator *iterator = calloc(1, sizeof(*iterator));
    if (iterator == NULL) sigil_abort_oom();
    retain_source(source);
    iterator->source = source;
    iterator->ops = ops;
    iterator->length = length;
    iterator->get = get;
    iterator->retain_source = retain_source;
    iterator->release_source = release_source;
    iterator->version = version;
    iterator->pull = NULL;
    iterator->captured_version = version == NULL ? 0 : version(source);
    iterator->range = 0;
    iterator->range_format = 0;
    iterator->map = 0;
    iterator->reversed = 0;
    iterator->string = 0;
    iterator->adapter = 0;
    iterator->adapter_error = 0;
    iterator->error = 0;
    iterator->failure = (sigil_pipeline_error_value){NULL, NULL};
    iterator->done = 0;
    iterator->index = 0;
    iterator->refcount = 1;
    return iterator;
}

void *sigil_range_iterator_new(int32_t start, int32_t stop, int32_t step, uint8_t inclusive) {
    if (step == 0) stop_at_zero_step();
    struct SigilIterator *iterator = calloc(1, sizeof(*iterator));
    if (iterator == NULL) sigil_abort_oom();
    iterator->source = NULL;
    iterator->ops = NULL;
    iterator->length = NULL;
    iterator->get = NULL;
    iterator->retain_source = NULL;
    iterator->release_source = NULL;
    iterator->version = NULL;
    iterator->pull = NULL;
    iterator->captured_version = 0;
    iterator->range = 1;
    iterator->range_format = 0;
    iterator->map = 0;
    iterator->reversed = 0;
    iterator->adapter = 0;
    iterator->adapter_error = 0;
    iterator->error = 0;
    iterator->failure = (sigil_pipeline_error_value){NULL, NULL};
    iterator->current = start;
    iterator->stop = stop;
    iterator->step = step;
    iterator->inclusive = inclusive;
    iterator->done = 0;
    iterator->index = 0;
    iterator->refcount = 1;
    return iterator;
}

void *sigil_range_iterator_new_i64(int64_t start, int64_t stop, int64_t step, uint8_t inclusive) {
    if (step == 0) stop_at_zero_step();
    struct SigilIterator *iterator = sigil_range_iterator_new(0, 0, 1, inclusive);
    iterator->current = start;
    iterator->stop = stop;
    iterator->step = step;
    iterator->range_format = 1;
    return iterator;
}

void *sigil_range_iterator_new_i8(int32_t start, int32_t stop, int32_t step, uint8_t inclusive) {
    struct SigilIterator *iterator = sigil_range_iterator_new(start, stop, step, inclusive);
    iterator->range_format = 2;
    return iterator;
}

void *sigil_range_iterator_new_byte(int32_t start, int32_t stop, int32_t step, uint8_t inclusive) {
    struct SigilIterator *iterator = sigil_range_iterator_new(start, stop, step, inclusive);
    iterator->range_format = 3;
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
static uint64_t list_version(const void *source) { return sigil_list_version((const sigil_list *)source); }
static uint64_t array_length(const void *source) { return sigil_array_len((const sigil_array *)source); }
static uint8_t array_get(const void *source, uint64_t index, void *destination) {
    return sigil_array_get((const sigil_array *)source, index, destination);
}
static void array_retain(void *source) { sigil_array_retain((sigil_array *)source); }
static void array_release(void *source) { sigil_array_release((sigil_array *)source); }
static uint64_t array_version(const void *source) { return sigil_array_version((const sigil_array *)source); }
static uint64_t set_length(const void *source) { return sigil_set_len((const sigil_set *)source); }
static uint8_t set_get(const void *source, uint64_t index, void *destination) {
    return sigil_set_get((const sigil_set *)source, index, destination);
}
static void set_retain(void *source) { sigil_set_retain((sigil_set *)source); }
static void set_release(void *source) { sigil_set_release((sigil_set *)source); }
static uint64_t set_version(const void *source) { return sigil_set_version((const sigil_set *)source); }
static uint64_t map_version(const void *source) { return sigil_map_version((const sigil_map *)source); }

static uint64_t string_length(const void *source) {
    return sigil_string_scalar_length((const sigil_string *)source);
}

static void string_retain(void *source) { sigil_string_retain((sigil_string *)source); }
static void string_release(void *source) { sigil_string_release((sigil_string *)source); }

void *sigil_tuple_iterator_new(sigil_tuple *tuple, const sigil_type_ops *ops) {
    return sigil_iterator_new(
        tuple,
        ops,
        tuple_length,
        tuple_get,
        tuple_retain,
        tuple_release,
        NULL
    );
}

void *sigil_list_iterator_new(sigil_list *list, const sigil_type_ops *ops) {
    return sigil_iterator_new(
        list,
        ops,
        list_length,
        list_get,
        list_retain,
        list_release,
        list_version
    );
}

void *sigil_array_iterator_new(sigil_array *array, const sigil_type_ops *ops) {
    return sigil_iterator_new(array, ops, array_length, array_get, array_retain, array_release, array_version);
}

void *sigil_set_iterator_new(sigil_set *set, const sigil_type_ops *ops) {
    return sigil_iterator_new(
        set,
        ops,
        set_length,
        set_get,
        set_retain,
        set_release,
        set_version
    );
}

void *sigil_string_iterator_new(sigil_string *string, const sigil_type_ops *ops) {
    struct SigilIterator *iterator = sigil_iterator_new(
        string, ops, string_length, NULL, string_retain, string_release, NULL
    );
    iterator->string = 1;
    iterator->byte_offset = 0;
    return iterator;
}

void *sigil_map_iterator_new(sigil_map *map, const sigil_type_ops *ops, uint64_t key_offset, uint64_t value_offset) {
    struct SigilIterator *iterator = sigil_iterator_new(
        map,
        ops,
        NULL,
        NULL,
        (void (*)(void *))sigil_map_retain,
        (void (*)(void *))sigil_map_release,
        map_version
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

static void fail_as_upstream(struct SigilIterator *iterator) {
    iterator->adapter_error = 2;
    sigil_pipeline_error(((struct SigilAdapterSource *)iterator->source)->upstream, &iterator->failure);
}

static uint8_t adapter_next(struct SigilIterator *iterator, void *output) {
    struct SigilAdapterSource *adapter = iterator->source;
    if (iterator->adapter_error != 0) return iterator->adapter_error;
    if (!adapter->callback_mode && !adapter->skip && adapter->remaining == 0) return 0;
    if (adapter->callback_mode) {
        uint8_t *input = malloc((size_t)adapter->ops->size);
        if (input == NULL) sigil_abort_oom();
        for (;;) {
            uint8_t status = sigil_iterator_next(adapter->upstream, input);
            if (status != 1) {
                free(input);
                if (status == 2) fail_as_upstream(iterator);
                return status;
            }
            status = ((uint8_t (*)(void *, void *, void *, void *))adapter->callback)(
                adapter->callback_target, adapter->environment, input, output
            );
            if (adapter->skip && status == 1) {
                sigil_value_copy(adapter->ops, output, input);
            }
            if (adapter->ops->release != NULL) adapter->ops->release(input);
            if (status != 0 || !adapter->skip) {
                free(input);
                if (status == 2) iterator->adapter_error = 2;
                return status;
            }
        }
    }
    if (adapter->skip && adapter->remaining != 0) {
        uint8_t *discarded = malloc((size_t)adapter->value_size);
        if (discarded == NULL) sigil_abort_oom();
        while (adapter->remaining != 0) {
            uint8_t status = sigil_iterator_next(adapter->upstream, discarded);
            if (status != 1) {
                free(discarded);
                if (status == 2) fail_as_upstream(iterator);
                return status;
            }
            --adapter->remaining;
            if (adapter->ops->release != NULL) adapter->ops->release(discarded);
        }
        free(discarded);
    }
    uint8_t status = sigil_iterator_next(adapter->upstream, output);
    if (status == 2) fail_as_upstream(iterator);
    if (!adapter->skip && status == 1) --adapter->remaining;
    return status;
}

static void *sigil_adapter_new(void *source, const sigil_type_ops *ops, int64_t count, uint8_t skip) {
    struct SigilAdapterSource *adapter = malloc(sizeof(*adapter));
    if (adapter == NULL) sigil_abort_oom();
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
    struct SigilIterator *iterator = calloc(1, sizeof(*iterator));
    if (iterator == NULL) {
        sigil_iterator_release(source);
        free(adapter);
        sigil_abort_oom();
    }
    iterator->source = adapter;
    iterator->ops = ops;
    iterator->length = NULL;
    iterator->get = NULL;
    iterator->retain_source = adapter_retain;
    iterator->release_source = adapter_release;
    iterator->version = NULL;
    iterator->pull = NULL;
    iterator->captured_version = 0;
    iterator->range = 0;
    iterator->map = 0;
    iterator->reversed = 0;
    iterator->adapter = 1;
    iterator->adapter_error = count < 0 ? 2 : 0;
    iterator->failure = count >= 0 ? (sigil_pipeline_error_value){NULL, NULL}
        : skip ? sigil_pipeline_error_new("negative_skip", "skip count must be non-negative")
               : sigil_pipeline_error_new("negative_take", "take count must be non-negative");
    iterator->error = 0;
    iterator->index = 0;
    iterator->refcount = 1;
    return iterator;
}

static void *sigil_callback_iterator_new(void *source, const sigil_type_ops *source_ops,
                                         const sigil_type_ops *output_ops, void *callback, void *callback_target,
                                         void *environment,
                                         uint8_t filter) {
    struct SigilAdapterSource *adapter = calloc(1, sizeof(*adapter));
    if (adapter == NULL) sigil_abort_oom();
    struct SigilIterator *iterator = calloc(1, sizeof(*iterator));
    if (iterator == NULL) {
        free(adapter);
        sigil_abort_oom();
    }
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
    iterator->version = NULL;
    iterator->captured_version = 0;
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

void *sigil_pull_iterator_new(void *source, const sigil_type_ops *ops, sigil_iterator_pull pull,
                              void (*release)(void *source)) {
    struct SigilIterator *iterator = calloc(1, sizeof(*iterator));
    if (iterator == NULL) sigil_abort_oom();
    iterator->source = source;
    iterator->ops = ops;
    iterator->pull = pull;
    iterator->release_source = release;
    iterator->refcount = 1;
    return iterator;
}

void *sigil_take_iterator_new(void *source, const sigil_type_ops *ops, int64_t count) {
    return sigil_adapter_new(source, ops, count, 0);
}

void *sigil_skip_iterator_new(void *source, const sigil_type_ops *ops, int64_t count) {
    return sigil_adapter_new(source, ops, count, 1);
}

static void range_store(const struct SigilIterator *iterator, int64_t value, void *output) {
    if (iterator->range_format == 1) *(int64_t *)output = value;
    else if (iterator->range_format == 2) *(int8_t *)output = (int8_t)value;
    else if (iterator->range_format == 3) *(uint8_t *)output = (uint8_t)value;
    else *(int32_t *)output = (int32_t)value;
}

void sigil_iterator_reverse(void *value) {
    struct SigilIterator *iterator = value;
    iterator->reversed = 1;
    if (iterator->string) {
        iterator->byte_offset = sigil_string_byte_length(iterator->source);
    }
    if (!iterator->range) return;
    uint8_t up = iterator->step > 0;
    uint64_t start = (uint64_t)iterator->current, stop = (uint64_t)iterator->stop;
    uint64_t stride = up ? (uint64_t)iterator->step : 0 - (uint64_t)iterator->step;
    uint8_t empty = up ? iterator->current > iterator->stop : iterator->current < iterator->stop;
    if (empty || (iterator->current == iterator->stop && !iterator->inclusive)) {
        iterator->done = 1;
        return;
    }
    uint64_t distance = up ? stop - start : start - stop;
    iterator->index = (iterator->inclusive ? distance : distance - 1) / stride;
}

uint8_t sigil_iterator_next(void *value, void *output) {
    struct SigilIterator *iterator = value;
    if (iterator == NULL) {
        return 2;
    }
    if (iterator->error != 0) return iterator->error;
    if (iterator->version != NULL && iterator->version(iterator->source) != iterator->captured_version) {
        iterator->error = 2;
        return 2;
    }
    if (iterator->range) {
        if (iterator->done) return 0;
        if (iterator->reversed) {
            /* `index` counts the steps from the start, so that no sum overflows. */
            uint64_t offset = iterator->index * (uint64_t)iterator->step;
            range_store(iterator, (int64_t)((uint64_t)iterator->current + offset), output);
            if (iterator->index == 0) iterator->done = 1;
            else --iterator->index;
            return 1;
        }
        uint8_t in_bounds = iterator->step > 0
            ? (iterator->inclusive ? iterator->current <= iterator->stop : iterator->current < iterator->stop)
            : (iterator->inclusive ? iterator->current >= iterator->stop : iterator->current > iterator->stop);
        if (!in_bounds) return 0;
        range_store(iterator, iterator->current, output);
        if ((iterator->step > 0 && iterator->current > INT64_MAX - iterator->step) ||
            (iterator->step < 0 && iterator->current < INT64_MIN - iterator->step)) {
            iterator->done = 1;
        } else {
            int64_t next = iterator->current + iterator->step;
            if (iterator->range_format != 1 && (next > INT32_MAX || next < INT32_MIN)) iterator->done = 1;
            else iterator->current = next;
        }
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
    if (iterator->pull != NULL) {
        /* The pulled body may drop the last other reference to this iterator; release it afterwards. */
        sigil_iterator_retain(iterator);
        uint8_t status = iterator->pull(iterator->source, output, &iterator->failure);
        if (status == 2) iterator->error = 2;
        sigil_iterator_release(iterator);
        return status;
    }
    if (iterator->index >= iterator->length(iterator->source)) {
        return 0;
    }
    if (iterator->string) {
        if (iterator->reversed) {
            iterator->byte_offset = sigil_string_previous_scalar(iterator->source, iterator->byte_offset, output);
            iterator->index += 1;
            return 1;
        }
        uint64_t next_offset = sigil_string_next_scalar(iterator->source, iterator->byte_offset, output);
        if (next_offset == 0) return 0;
        iterator->byte_offset = next_offset;
    } else {
        uint64_t last = iterator->length(iterator->source) - 1;
        iterator->get(iterator->source, iterator->reversed ? last - iterator->index : iterator->index, output);
    }
    iterator->index += 1;
    return 1;
}

sigil_list *sigil_iterator_to_list(void *value, const sigil_type_ops *ops) {
    sigil_list *result = sigil_list_new(ops, NULL, 0);
    void *element = malloc((size_t)ops->size);
    if (result == NULL || element == NULL) sigil_abort_oom();
    while (sigil_iterator_next(value, element) == 1) {
        if (!sigil_list_append(result, element)) sigil_abort_oom();
        if (ops->release != NULL) ops->release(element);
    }
    free(element);
    sigil_iterator_release(value);
    return result;
}

void sigil_iterator_retain(void *value) {
    struct SigilIterator *iterator = value;
    if (iterator != NULL) {
        ++iterator->refcount;
    }
}

/* The references to a cursor, plus the other references to each cursor that it reads. */
int64_t sigil_iterator_owners(void *value) {
    const struct SigilIterator *iterator = value;
    uint64_t owners = iterator->refcount;
    while (iterator->adapter) {
        iterator = ((const struct SigilAdapterSource *)iterator->source)->upstream;
        owners += iterator->refcount - 1;
    }
    return (int64_t)owners;
}

void sigil_iterator_release(void *value) {
    struct SigilIterator *iterator = value;
    if (iterator == NULL) {
        return;
    }
    if (--iterator->refcount == 0) {
        if (!iterator->range) iterator->release_source(iterator->source);
        if (iterator->failure.code != NULL) sigil_pipeline_error_release(&iterator->failure);
        free(iterator);
    }
}
