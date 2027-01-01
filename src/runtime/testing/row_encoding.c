#include "../containers_internal.h"
#include "../lists_internal.h"
#include "property.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* The typed encoding of a value of a row or of an explicit case (SEP-122), version 1. Each value has a tag,
 * lengths and counts, the exact bits of floats, variant tags, record fields in the order of the declaration and
 * map entries in insertion order. Two values of one type have the same text only when they are equal. */

typedef struct {
    text_buffer text;
    const void **seen; /* the mutable containers of the value, to find a second reference */
    size_t count, capacity;
    uint8_t refused;
} encoding;

static void put(encoding *out, const char *word) {
    sigil_text_add(&out->text, word, strlen(word));
}

static void put_number(encoding *out, const char *tag, uint64_t number, const char *end) {
    char digits[48];
    snprintf(digits, sizeof(digits), "%s%" PRIu64 "%s", tag, number, end);
    put(out, digits);
}

static void put_signed(encoding *out, const char *tag, int64_t number) {
    char digits[48];
    snprintf(digits, sizeof(digits), "%s%" PRId64 ";", tag, number);
    put(out, digits);
}

/* A container that can still change may appear once. A second reference, or a cycle, would not come back from
 * the encoding as one container. */
static uint8_t first_visit(encoding *out, const void *container, uint8_t frozen) {
    if (frozen) return 1;
    for (size_t index = 0; index < out->count; ++index) {
        if (out->seen[index] == container) {
            out->refused = 1;
            return 0;
        }
    }
    if (out->count == out->capacity) {
        out->capacity = out->capacity == 0 ? 16 : out->capacity * 2;
        const void **grown = realloc(out->seen, out->capacity * sizeof(*grown));
        if (grown == NULL) abort();
        out->seen = grown;
    }
    out->seen[out->count++] = container;
    return 1;
}

static void encode(encoding *out, const shape *shape, const void *value, unsigned depth);

static void encode_list(encoding *out, const struct shape *element, const sigil_list *list, unsigned depth) {
    put_number(out, "", list->length, "[");
    for (uint64_t index = 0; index < list->length && !out->refused; ++index)
        encode(out, element, list->data + index * element->ops->size, depth);
    put(out, "]");
}

static void *empty_slot(const shape *shape) {
    void *slot = calloc(1, shape->ops->size == 0 ? 1 : shape->ops->size);
    if (slot == NULL) abort();
    return slot;
}

static void drop(const shape *shape, void *slot) {
    if (shape->ops->release != NULL) shape->ops->release(slot);
}

static void encode_parts(encoding *out, const shape *shape, const uint8_t *bytes, unsigned depth) {
    put_number(out, "", shape->count, "[");
    for (uint64_t part = 0; part < shape->count && !out->refused; ++part)
        encode(out, shape->parts[part], bytes + shape->offsets[part], depth);
    put(out, "]");
}

static void encode(encoding *out, const shape *shape, const void *value, unsigned depth) {
    const uint8_t *bytes = value;
    /* Only a cycle through frozen values, or a chain that no source writes, goes this deep. */
    if (++depth > 10000) out->refused = 1;
    if (out->refused) return;
    switch ((shape_kind)shape->kind) {
        case SHAPE_NONE:
            put(out, "n;");
            break;
        case SHAPE_BOOL:
            put(out, *bytes & 1 ? "b1;" : "b0;");
            break;
        case SHAPE_BYTE:
            put_signed(out, "y", *bytes);
            break;
        case SHAPE_CHAR:
            put_signed(out, "c", *(const uint32_t *)value);
            break;
        case SHAPE_INT8:
            put_signed(out, "i8:", *(const int8_t *)value);
            break;
        case SHAPE_INT32:
            put_signed(out, "i32:", *(const int32_t *)value);
            break;
        case SHAPE_INT64:
            put_signed(out, "i64:", *(const int64_t *)value);
            break;
        case SHAPE_FLOAT32: {
            uint32_t bits;
            memcpy(&bits, value, sizeof(bits));
            put_number(out, "g", bits, ";");
            break;
        }
        case SHAPE_FLOAT64: {
            uint64_t bits;
            memcpy(&bits, value, sizeof(bits));
            put_number(out, "f", bits, ";");
            break;
        }
        case SHAPE_STRING: {
            const sigil_string *text = *(sigil_string *const *)value;
            put_number(out, "s", text->byte_length, ":");
            sigil_text_add(&out->text, (const char *)text->bytes, text->byte_length);
            break;
        }
        case SHAPE_LIST:
        case SHAPE_VARIADIC_TUPLE: {
            const sigil_list *list = *(sigil_list *const *)value;
            uint8_t is_list = shape->kind == SHAPE_LIST;
            put(out, is_list ? "L" : "V");
            if (first_visit(out, list, !is_list || list->frozen)) encode_list(out, shape->parts[0], list, depth);
            break;
        }
        case SHAPE_ARRAY: {
            const sigil_array *array = *(sigil_array *const *)value;
            if (!first_visit(out, array, array->frozen)) break;
            void *slot = empty_slot(shape->parts[0]);
            put_number(out, "A", shape->length, "[");
            for (uint64_t index = 0; index < shape->length && !out->refused; ++index) {
                sigil_array_get(array, index, slot);
                encode(out, shape->parts[0], slot, depth);
                drop(shape->parts[0], slot);
            }
            put(out, "]");
            free(slot);
            break;
        }
        case SHAPE_SET: {
            const sigil_set *set = *(sigil_set *const *)value;
            if (!first_visit(out, set, set->list->frozen)) break;
            void *slot = empty_slot(shape->parts[0]);
            put_number(out, "S", sigil_set_len(set), "[");
            for (uint64_t index = 0; index < sigil_set_len(set) && !out->refused; ++index) {
                if (!sigil_set_get(set, index, slot)) continue;
                encode(out, shape->parts[0], slot, depth);
                drop(shape->parts[0], slot);
            }
            put(out, "]");
            free(slot);
            break;
        }
        case SHAPE_MAP: {
            const sigil_map *map = *(sigil_map *const *)value;
            if (!first_visit(out, map, map->frozen)) break;
            sigil_list *keys = sigil_map_keys(map), *values = sigil_map_values(map);
            put_number(out, "M", keys->length, "[");
            for (uint64_t index = 0; index < keys->length && !out->refused; ++index) {
                encode(out, shape->parts[0], sigil_list_at(keys, index), depth);
                encode(out, shape->parts[1], sigil_list_at(values, index), depth);
            }
            put(out, "]");
            sigil_list_release(keys);
            sigil_list_release(values);
            break;
        }
        case SHAPE_TUPLE:
            put(out, "T");
            encode_parts(out, shape, bytes, depth);
            break;
        case SHAPE_RECORD:
            put_number(out, "C", strlen(shape->name), ":");
            put(out, shape->name);
            encode_parts(out, shape, bytes, depth);
            break;
        case SHAPE_CELL:
            encode(out, shape->parts[0], (*(sigil_enum *const *)value)->fields, depth);
            break;
        case SHAPE_ENUM: {
            const sigil_enum *cell = *(sigil_enum *const *)value;
            put_number(out, "E", cell->tag, ":");
            encode(out, shape->parts[cell->tag], cell->fields, depth);
            break;
        }
        case SHAPE_OPTION:
            if (*bytes & 1) {
                put(out, "O1");
                encode(out, shape->parts[0], bytes + shape->offsets[0], depth);
            } else {
                put(out, "O0;");
            }
            break;
        case SHAPE_RESULT: {
            uint8_t failed = !(*bytes & 1);
            put(out, failed ? "R1" : "R0");
            encode(out, shape->parts[failed], bytes + shape->offsets[failed], depth);
            break;
        }
        case SHAPE_UNION:
        case SHAPE_NATIVE_UNION: {
            uint32_t member = 0;
            if (shape->kind == SHAPE_NATIVE_UNION) {
                memcpy(&member, bytes, sizeof(member));
            } else {
                member = *bytes;
            }
            if (member >= shape->count) {
                out->refused = 1;
                break;
            }
            put_number(out, "U", member, ":");
            encode(out, shape->parts[member], bytes + shape->offsets[member], depth);
            break;
        }
        case SHAPE_OPAQUE:
            out->refused = 1;
            break;
    }
}

static sigil_string *text_string(text_buffer *text) {
    sigil_string *result = sigil_string_measured((const uint8_t *)(text->bytes == NULL ? "" : text->bytes), text->length);
    free(text->bytes);
    return result;
}

/* Empty when the value holds one list, set, map or array twice, a cycle, or something without an encoding. */
sigil_string *sigil_typed_encoding(const shape *shape, const void *value) {
    encoding out = {{NULL, 0, 0}, NULL, 0, 0, 0};
    put(&out, "v1 ");
    encode(&out, shape, value, 0);
    free(out.seen);
    if (out.refused) out.text.length = 0;
    return text_string(&out.text);
}

/* The value as Sigil source, as a report of a failed row shows it. */
sigil_string *sigil_typed_text(const shape *shape, const void *value) {
    text_buffer text = {NULL, 0, 0};
    sigil_show(shape, value, &text);
    return text_string(&text);
}
