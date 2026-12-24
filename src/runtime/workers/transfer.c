#include "transfer.h"

#include "../containers_internal.h"

/* The objects that the message reaches more than once, with their copies: the receiver gets one object where the
 * sender has one. An open-addressing table keyed by address. */
typedef struct {
    const void *original;
    void *copy;
} copied;

typedef struct {
    copied *entries;
    uint64_t capacity;
    uint64_t count;
} memo;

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

static void memo_add(memo *seen, const void *original, void *copy) {
    if (seen->count * 2 >= seen->capacity) {
        uint64_t capacity = seen->capacity == 0 ? 16 : seen->capacity * 2;
        copied *entries = calloc((size_t)capacity, sizeof(*entries));
        if (entries == NULL) sigil_abort_oom();
        for (uint64_t index = 0; index < seen->capacity; ++index) {
            const copied *entry = &seen->entries[index];
            if (entry->original != NULL) *memo_slot(entries, capacity, entry->original) = *entry;
        }
        free(seen->entries);
        seen->entries = entries;
        seen->capacity = capacity;
    }
    *memo_slot(seen->entries, seen->capacity, original) = (copied){original, copy};
    ++seen->count;
}

static void *memo_find(const memo *seen, const void *original) {
    return seen->capacity == 0 ? NULL : memo_slot(seen->entries, seen->capacity, original)->copy;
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

static uint8_t walk(const sigil_shape *shape, uint8_t *slot, object_visitor visit);

static uint8_t walk_items(const sigil_shape *shape, uint8_t *data, uint64_t count, uint64_t size,
                          object_visitor visit) {
    if (shape == NULL) return 1;
    for (uint64_t index = 0; index < count; ++index) {
        if (!walk(shape, data + index * size, visit)) return 0;
    }
    return 1;
}

static uint8_t walk_object(const sigil_shape *shape, void *object, object_visitor visit) {
    if (object == NULL) return 1;
    if (!visit(shape, object)) return 0;
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_LIST: {
            const sigil_list *list = object;
            return walk_items(shape->parts[0].shape, list->data, list->length, list->ops.size, visit);
        }
        case SHAPE_SET: {
            const sigil_list *list = ((const sigil_set *)object)->list;
            return walk_items(shape->parts[0].shape, list->data, list->length, list->ops.size, visit);
        }
        case SHAPE_ARRAY: {
            const sigil_array *array = object;
            return walk_items(shape->parts[0].shape, array->data, array->length, array->ops.size, visit);
        }
        case SHAPE_MAP: {
            const sigil_map *map = object;
            return walk_items(shape->parts[0].shape, map->keys, map->length, map->key_ops.size, visit) &&
                   walk_items(shape->parts[1].shape, map->values, map->length, map->value_ops.size, visit);
        }
        default: return 1;
    }
}

static uint8_t walk(const sigil_shape *shape, uint8_t *slot, object_visitor visit) {
    if (shape == NULL) return 1;
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_STRUCT:
            for (uint32_t index = 0; index < shape->part_count; ++index) {
                if (!walk(shape->parts[index].shape, slot + shape->parts[index].offset, visit)) return 0;
            }
            return 1;
        case SHAPE_OPTION:
        case SHAPE_RESULT:
        case SHAPE_UNION: {
            const sigil_shape_part *part = active_part(shape, slot);
            return part == NULL || walk(part->shape, slot + part->offset, visit);
        }
        default: {
            void *object;
            memcpy(&object, slot, sizeof(object));
            return walk_object(shape, object, visit);
        }
    }
}

/* Whether nothing else refers to an object. */
static uint8_t is_unique(const sigil_shape *shape, void *object) {
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_STRING: return ((const sigil_string *)object)->refcount == 1;
        case SHAPE_COMPLEX: return 1;
        case SHAPE_LIST: return ((const sigil_list *)object)->refcount == 1;
        case SHAPE_SET: return ((const sigil_set *)object)->refcount == 1 && ((const sigil_set *)object)->list->refcount == 1;
        case SHAPE_ARRAY: return ((const sigil_array *)object)->refcount == 1;
        case SHAPE_MAP: return ((const sigil_map *)object)->refcount == 1;
        /* A handle belongs to one worker, so another worker always gets a new one. */
        default: return 0;
    }
}

static uint8_t adopt_handle(const sigil_shape *shape, void *object) {
    if (shape->kind == SHAPE_HANDLE && shape->adopt != NULL) shape->adopt(object);
    return 1;
}

void sigil_message_adopt(const sigil_message_type *type, void *slot) {
    if (type->has_channel_ends) walk(type->shape, slot, adopt_handle);
}

/* Copies. The slot starts with the bytes of the original, and each pointer in it becomes a pointer to a copy. */

static void copy_value(memo *seen, const sigil_shape *shape, uint8_t *slot);

static uint8_t *copy_items(memo *seen, const sigil_shape *shape, const uint8_t *data, uint64_t count,
                           const sigil_type_ops *ops) {
    if (count == 0) return NULL;
    uint8_t *items = sigil_alloc_payload(count, (size_t)ops->size, ops->alignment);
    if (items == NULL) sigil_abort_oom();
    memcpy(items, data, (size_t)(count * ops->size));
    if (shape != NULL) {
        for (uint64_t index = 0; index < count; ++index) copy_value(seen, shape, items + index * ops->size);
    }
    return items;
}

static uint64_t *copy_index(const uint64_t *index, uint64_t capacity) {
    if (capacity == 0) return NULL;
    uint64_t *copy = allocate((size_t)capacity * sizeof(*copy));
    memcpy(copy, index, (size_t)capacity * sizeof(*copy));
    return copy;
}

static sigil_list *copy_list(memo *seen, const sigil_shape *shape, const sigil_list *list) {
    sigil_list *copy = allocate(sizeof(*copy));
    *copy = *list;
    copy->refcount = 1;
    copy->capacity = list->length;
    if (list->refcount > 1) memo_add(seen, list, copy);
    copy->data = copy_items(seen, shape->parts[0].shape, list->data, list->length, &list->ops);
    return copy;
}

/* The hashes of the elements do not depend on their addresses, so the index stays right. */
static sigil_set *copy_set(memo *seen, const sigil_shape *shape, const sigil_set *set) {
    sigil_set *copy = allocate(sizeof(*copy));
    *copy = *set;
    copy->refcount = 1;
    if (set->refcount > 1) memo_add(seen, set, copy);
    copy->list = copy_list(seen, shape, set->list);
    copy->index = copy_index(set->index, set->index_capacity);
    return copy;
}

static sigil_array *copy_array(memo *seen, const sigil_shape *shape, const sigil_array *array) {
    sigil_array *copy = allocate(sizeof(*copy));
    *copy = *array;
    copy->refcount = 1;
    if (array->refcount > 1) memo_add(seen, array, copy);
    copy->data = copy_items(seen, shape->parts[0].shape, array->data, array->length, &array->ops);
    return copy;
}

static sigil_map *copy_map(memo *seen, const sigil_shape *shape, const sigil_map *map) {
    sigil_map *copy = allocate(sizeof(*copy));
    *copy = *map;
    copy->refcount = 1;
    copy->capacity = map->length;
    if (map->refcount > 1) memo_add(seen, map, copy);
    copy->keys = copy_items(seen, shape->parts[0].shape, map->keys, map->length, &map->key_ops);
    copy->values = copy_items(seen, shape->parts[1].shape, map->values, map->length, &map->value_ops);
    copy->index = copy_index(map->index, map->index_capacity);
    return copy;
}

static sigil_string *copy_string(memo *seen, const sigil_string *text) {
    sigil_string *copy = allocate(sizeof(*copy));
    *copy = *text;
    copy->refcount = 1;
    /* The bytes of a literal are a constant of the program, which every worker can read. */
    if (text->owns_bytes && text->byte_length > 0) {
        copy->bytes = allocate((size_t)text->byte_length);
        memcpy(copy->bytes, text->bytes, (size_t)text->byte_length);
    }
    if (text->refcount > 1) memo_add(seen, text, copy);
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
        /* Every handle starts with its count. */
        case SHAPE_HANDLE: ++*(uint64_t *)object; break;
        default: abort();
    }
}

static void *copy_object(memo *seen, const sigil_shape *shape, void *object) {
    void *known = memo_find(seen, object);
    if (known != NULL) {
        add_reference(shape, known);
        return known;
    }
    switch ((sigil_shape_kind)shape->kind) {
        case SHAPE_STRING: return copy_string(seen, object);
        case SHAPE_COMPLEX: {
            void *copy = allocate(2 * sizeof(double));
            memcpy(copy, object, 2 * sizeof(double));
            return copy;
        }
        case SHAPE_LIST: return copy_list(seen, shape, object);
        case SHAPE_SET: return copy_set(seen, shape, object);
        case SHAPE_ARRAY: return copy_array(seen, shape, object);
        case SHAPE_MAP: return copy_map(seen, shape, object);
        case SHAPE_HANDLE: {
            void *copy = shape->share(object);
            if (*(uint64_t *)object > 1) memo_add(seen, object, copy);
            return copy;
        }
        default: abort();
    }
}

static void copy_value(memo *seen, const sigil_shape *shape, uint8_t *slot) {
    if (shape == NULL) return;
    if (shape->kind == SHAPE_STRUCT) {
        for (uint32_t index = 0; index < shape->part_count; ++index) {
            copy_value(seen, shape->parts[index].shape, slot + shape->parts[index].offset);
        }
        return;
    }
    if (shape->kind > SHAPE_STRUCT && shape->kind != SHAPE_HANDLE) {
        const sigil_shape_part *part = active_part(shape, slot);
        if (part != NULL) copy_value(seen, part->shape, slot + part->offset);
        return;
    }
    void *object;
    memcpy(&object, slot, sizeof(object));
    if (object == NULL) return;
    object = copy_object(seen, shape, object);
    memcpy(slot, &object, sizeof(object));
}

void sigil_message_release(const sigil_message_type *type, void *slot) {
    if (type->shape != NULL && type->ops->release != NULL) type->ops->release(slot);
}

void sigil_transfer(const sigil_message_type *type, void *slot) {
    if (walk(type->shape, slot, is_unique)) return;
    size_t size = (size_t)type->ops->size;
    void *original = allocate(size);
    memcpy(original, slot, size);
    memo seen = {0};
    copy_value(&seen, type->shape, slot);
    free(seen.entries);
    sigil_message_release(type, original);
    free(original);
}
