#include "transfer.h"

#include "../containers_internal.h"

typedef struct {
    const void *original;
    void *copy;
} copied;

/* The fields of an enum cell. */
typedef struct {
    const sigil_shape *shape;
    uint8_t *slot;
} pending_fields;

/* One pass over a message. */
typedef struct {
    /* The objects that the message reaches more than once, with their copies: the receiver gets one object where
     * the sender has one. An open-addressing table keyed by address. */
    copied *entries;
    uint64_t capacity;
    uint64_t count;
    /* An enum can contain itself, so a chain of cells has any length. Their fields wait here instead of on the
     * stack. */
    pending_fields *pending;
    uint64_t pending_count;
    uint64_t pending_capacity;
} crossing;

static void *allocate(size_t size) {
    void *memory = malloc(size);
    if (memory == NULL) sigil_abort_oom();
    return memory;
}

static copied *memo_slot(const copied *entries, uint64_t capacity, const void *original) {
    uint64_t hash = ((uint64_t)(uintptr_t)original >> 4) * UINT64_C(0x9E3779B97F4A7C15);
    uint64_t index = (hash >> 32) & (capacity - 1);
    while (entries[index].original != NULL && entries[index].original != original) index = (index + 1) & (capacity - 1);
    return (copied *)&entries[index];
}

static void memo_add(crossing *state, const void *original, void *copy) {
    if (state->count * 2 >= state->capacity) {
        uint64_t capacity = state->capacity == 0 ? 16 : state->capacity * 2;
        copied *entries = calloc((size_t)capacity, sizeof(*entries));
        if (entries == NULL) sigil_abort_oom();
        for (uint64_t index = 0; index < state->capacity; ++index) {
            const copied *entry = &state->entries[index];
            if (entry->original != NULL) *memo_slot(entries, capacity, entry->original) = *entry;
        }
        free(state->entries);
        state->entries = entries;
        state->capacity = capacity;
    }
    *memo_slot(state->entries, state->capacity, original) = (copied){original, copy};
    ++state->count;
}

static void *memo_find(const crossing *state, const void *original) {
    return state->capacity == 0 ? NULL : memo_slot(state->entries, state->capacity, original)->copy;
}

static void add_fields(crossing *state, const sigil_shape *shape, sigil_enum *cell) {
    const sigil_shape *fields = shape->parts[cell->tag].shape;
    if (fields == NULL) return;
    if (state->pending_count == state->pending_capacity) {
        state->pending_capacity = state->pending_capacity == 0 ? 16 : state->pending_capacity * 2;
        state->pending = realloc(state->pending, (size_t)state->pending_capacity * sizeof(*state->pending));
        if (state->pending == NULL) sigil_abort_oom();
    }
    state->pending[state->pending_count++] = (pending_fields){fields, cell->fields};
}

static void end_crossing(crossing *state) {
    free(state->entries);
    free(state->pending);
}

/* The part of an Option, a Result or a union that the value holds, or NULL for one without a value. */
static const sigil_shape_part *active_part(const sigil_shape *shape, const uint8_t *slot) {
    switch (shape->kind) {
        case SHAPE_OPTION: return *slot ? &shape->parts[0] : NULL;
        case SHAPE_RESULT: return &shape->parts[*slot ? 0 : 1];
        default: return *slot < shape->part_count ? &shape->parts[*slot] : NULL;
    }
}

/* Show each object of a value to `visit`, until one of the calls returns 0. */
typedef uint8_t (*object_visitor)(const sigil_shape *shape, void *object);

static uint8_t walk(crossing *state, const sigil_shape *shape, uint8_t *slot, object_visitor visit);

static uint8_t walk_items(crossing *state, const sigil_shape *shape, uint8_t *data, uint64_t count, uint64_t size,
                          object_visitor visit) {
    if (shape == NULL) return 1;
    for (uint64_t index = 0; index < count; ++index) {
        if (!walk(state, shape, data + index * size, visit)) return 0;
    }
    return 1;
}

static uint8_t walk_object(crossing *state, const sigil_shape *shape, void *object, object_visitor visit) {
    if (object == NULL) return 1;
    if (!visit(shape, object)) return 0;
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_LIST: {
            const sigil_list *list = object;
            return walk_items(state, shape->parts[0].shape, list->data, list->length, list->ops.size, visit);
        }
        case SHAPE_SET: {
            const sigil_list *list = ((const sigil_set *)object)->list;
            sigil_set_close(object);
            return walk_items(state, shape->parts[0].shape, list->data, list->length, list->ops.size, visit);
        }
        case SHAPE_ARRAY: {
            const sigil_array *array = object;
            return walk_items(state, shape->parts[0].shape, array->data, array->length, array->ops.size, visit);
        }
        case SHAPE_MAP: {
            const sigil_map *map = object;
            sigil_map_close(map);
            return walk_items(state, shape->parts[0].shape, map->keys, map->length, map->key_ops.size, visit) &&
                   walk_items(state, shape->parts[1].shape, map->values, map->length, map->value_ops.size, visit);
        }
        case SHAPE_ENUM: {
            sigil_enum *cell = object;
            if (cell->count > 1) {
                if (memo_find(state, cell) != NULL) return 1;
                memo_add(state, cell, cell);
            }
            add_fields(state, shape, cell);
            return 1;
        }
        default: return 1;
    }
}

static uint8_t walk(crossing *state, const sigil_shape *shape, uint8_t *slot, object_visitor visit) {
    if (shape == NULL) return 1;
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_STRUCT:
            for (uint32_t index = 0; index < shape->part_count; ++index) {
                if (!walk(state, shape->parts[index].shape, slot + shape->parts[index].offset, visit)) return 0;
            }
            return 1;
        case SHAPE_OPTION:
        case SHAPE_RESULT:
        case SHAPE_UNION: {
            const sigil_shape_part *part = active_part(shape, slot);
            return part == NULL || walk(state, part->shape, slot + part->offset, visit);
        }
        default: {
            void *object;
            memcpy(&object, slot, sizeof(object));
            return walk_object(state, shape, object, visit);
        }
    }
}

static uint8_t walk_message(const sigil_message_type *type, uint8_t *slot, object_visitor visit) {
    crossing state = {0};
    uint8_t completed = walk(&state, type->shape, slot, visit);
    while (completed && state.pending_count > 0) {
        pending_fields fields = state.pending[--state.pending_count];
        completed = walk(&state, fields.shape, fields.slot, visit);
    }
    end_crossing(&state);
    return completed;
}

/* Whether nothing else refers to an object. */
static uint8_t is_unique(const sigil_shape *shape, void *object) {
    switch ((sigil_shape_kind)shape->kind) {
        /* A literal has the count 0: it is a constant that every worker can read. */
        case SHAPE_STRING: return ((const sigil_string *)object)->refcount <= 1;
        case SHAPE_COMPLEX: return 1;
        case SHAPE_LIST: return ((const sigil_list *)object)->refcount == 1;
        case SHAPE_SET: return ((const sigil_set *)object)->refcount == 1 && ((const sigil_set *)object)->list->refcount == 1;
        case SHAPE_ARRAY: return ((const sigil_array *)object)->refcount == 1;
        case SHAPE_MAP: return ((const sigil_map *)object)->refcount == 1;
        /* So has the cell of a variant without fields. */
        case SHAPE_ENUM: return ((const sigil_enum *)object)->count <= 1;
        case SHAPE_MATRIX: return *(const uint64_t *)object == 1;
        /* A handle belongs to one worker, so another worker always gets a new one. */
        default: return 0;
    }
}

static uint8_t adopt_handle(const sigil_shape *shape, void *object) {
    if (shape->kind == SHAPE_HANDLE && shape->adopt != NULL) shape->adopt(object);
    return 1;
}

void sigil_message_adopt(const sigil_message_type *type, void *slot) {
    if (type->has_channel_ends) walk_message(type, slot, adopt_handle);
}

/* Copies. The slot starts with the bytes of the original, and each pointer in it becomes a pointer to a copy. */

static void copy_value(crossing *state, const sigil_shape *shape, uint8_t *slot);

static void copy_items_into(crossing *state, const sigil_shape *shape, const uint8_t *data, uint64_t count,
                             const sigil_type_ops *ops, uint8_t *items) {
    if (count == 0) return;
    memcpy(items, data, (size_t)(count * ops->size));
    if (shape != NULL) {
        for (uint64_t index = 0; index < count; ++index) copy_value(state, shape, items + index * ops->size);
    }
}

static uint8_t *copy_items(crossing *state, const sigil_shape *shape, const uint8_t *data, uint64_t count,
                           const sigil_type_ops *ops) {
    if (count == 0) return NULL;
    uint8_t *items = sigil_alloc_payload(count, (size_t)ops->size, ops->alignment);
    if (items == NULL) sigil_abort_oom();
    copy_items_into(state, shape, data, count, ops, items);
    return items;
}

static uint64_t *copy_index(const uint64_t *index, uint64_t capacity) {
    if (capacity == 0) return NULL;
    uint64_t *copy = allocate((size_t)capacity * sizeof(*copy));
    memcpy(copy, index, (size_t)capacity * sizeof(*copy));
    return copy;
}

static sigil_list *copy_list(crossing *state, const sigil_shape *shape, const sigil_list *list) {
    sigil_list *copy = allocate(sizeof(*copy));
    *copy = *list;
    copy->inside = 0; /* this block is the header alone; the elements get storage of their own */
    copy->refcount = 1;
    copy->capacity = list->length;
    if (list->refcount > 1) memo_add(state, list, copy);
    copy->data = copy_items(state, shape->parts[0].shape, list->data, list->length, &list->ops);
    return copy;
}

/* The hashes of the elements do not depend on their addresses, so the index stays right. */
static sigil_set *copy_set(crossing *state, const sigil_shape *shape, const sigil_set *set) {
    sigil_set *copy = allocate(sizeof(*copy));
    sigil_set_close(set);
    *copy = *set;
    copy->holes = (sigil_holes){0};
    copy->refcount = 1;
    if (set->refcount > 1) memo_add(state, set, copy);
    copy->list = copy_list(state, shape, set->list);
    copy->index = copy_index(set->index, set->index_capacity);
    return copy;
}

static sigil_array *copy_array(crossing *state, const sigil_shape *shape, const sigil_array *array) {
    /* The array constructor puts the elements in the header's block, as every other array has them. */
    sigil_array *copy = sigil_array_new_unset(&array->ops, array->length);
    copy->frozen = array->frozen;
    copy->held = array->held;
    copy->mutation_version = array->mutation_version;
    if (array->refcount > 1) memo_add(state, array, copy);
    copy_items_into(state, shape->parts[0].shape, array->data, array->length, &array->ops, copy->data);
    return copy;
}

static sigil_map *copy_map(crossing *state, const sigil_shape *shape, const sigil_map *map) {
    sigil_map *copy = allocate(sizeof(*copy));
    sigil_map_close(map);
    *copy = *map;
    copy->holes = (sigil_holes){0};
    copy->refcount = 1;
    copy->capacity = map->length;
    if (map->refcount > 1) memo_add(state, map, copy);
    copy->keys = copy_items(state, shape->parts[0].shape, map->keys, map->length, &map->key_ops);
    copy->values = copy_items(state, shape->parts[1].shape, map->values, map->length, &map->value_ops);
    copy->index = copy_index(map->index, map->index_capacity);
    return copy;
}

static sigil_string *copy_string(crossing *state, sigil_string *text) {
    if (text->refcount == 0) return text;
    /* The bytes of a literal are a constant of the program, which every worker can read. */
    sigil_string *copy = text->storage == SIGIL_BYTES_STATIC
        ? sigil_string_new_static(text->bytes, text->byte_length, text->scalar_length)
        : sigil_string_new(text->bytes, text->byte_length, text->scalar_length);
    if (text->refcount > 1) memo_add(state, text, copy);
    return copy;
}

static sigil_enum *copy_enum(crossing *state, const sigil_shape *shape, sigil_enum *cell) {
    if (cell->count == 0) return cell;
    size_t size = sizeof(*cell) + (size_t)sigil_enum_fields(cell)->size;
    sigil_enum *copy = allocate(size);
    memcpy(copy, cell, size);
    copy->count = 1;
    if (cell->count > 1) memo_add(state, cell, copy);
    add_fields(state, shape, copy);
    return copy;
}

/* Every counted object has its own place for the count. */
static void add_reference(const sigil_shape *shape, void *object) {
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_STRING: ++((sigil_string *)object)->refcount; break;
        case SHAPE_LIST: ++((sigil_list *)object)->refcount; break;
        case SHAPE_SET: ++((sigil_set *)object)->refcount; break;
        case SHAPE_ARRAY: ++((sigil_array *)object)->refcount; break;
        case SHAPE_MAP: ++((sigil_map *)object)->refcount; break;
        case SHAPE_ENUM: ++((sigil_enum *)object)->count; break;
        /* Every handle starts with its count, and so does a matrix. */
        case SHAPE_MATRIX:
        case SHAPE_HANDLE: ++*(uint64_t *)object; break;
        default: abort();
    }
}

static void *copy_object(crossing *state, const sigil_shape *shape, void *object) {
    void *known = memo_find(state, object);
    if (known != NULL) {
        add_reference(shape, known);
        return known;
    }
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_STRING: return copy_string(state, object);
        case SHAPE_COMPLEX: {
            void *copy = allocate(2 * sizeof(double));
            memcpy(copy, object, 2 * sizeof(double));
            return copy;
        }
        case SHAPE_LIST: return copy_list(state, shape, object);
        case SHAPE_SET: return copy_set(state, shape, object);
        case SHAPE_ARRAY: return copy_array(state, shape, object);
        case SHAPE_MAP: return copy_map(state, shape, object);
        case SHAPE_ENUM: return copy_enum(state, shape, object);
        case SHAPE_MATRIX:
        case SHAPE_HANDLE: {
            void *copy = shape->share(object);
            if (*(uint64_t *)object > 1) memo_add(state, object, copy);
            return copy;
        }
        default: abort();
    }
}

static void copy_value(crossing *state, const sigil_shape *shape, uint8_t *slot) {
    if (shape == NULL) return;
    if (shape->kind == SHAPE_STRUCT) {
        for (uint32_t index = 0; index < shape->part_count; ++index) {
            copy_value(state, shape->parts[index].shape, slot + shape->parts[index].offset);
        }
        return;
    }
    if (shape->kind > SHAPE_STRUCT && shape->kind < SHAPE_HANDLE) {
        const sigil_shape_part *part = active_part(shape, slot);
        if (part != NULL) copy_value(state, part->shape, slot + part->offset);
        return;
    }
    void *object;
    memcpy(&object, slot, sizeof(object));
    if (object == NULL) return;
    object = copy_object(state, shape, object);
    memcpy(slot, &object, sizeof(object));
}

void sigil_message_release(const sigil_message_type *type, void *slot) {
    if (type->shape != NULL && type->ops->release != NULL) type->ops->release(slot);
}

void sigil_transfer(const sigil_message_type *type, void *slot) {
    if (walk_message(type, slot, is_unique)) return;
    size_t size = (size_t)type->ops->size;
    void *original = allocate(size);
    memcpy(original, slot, size);
    crossing state = {0};
    copy_value(&state, type->shape, slot);
    while (state.pending_count > 0) {
        pending_fields fields = state.pending[--state.pending_count];
        copy_value(&state, fields.shape, fields.slot);
    }
    end_crossing(&state);
    sigil_message_release(type, original);
    free(original);
}
