#include "../lists_internal.h"
#include "../containers_internal.h"
#include "property.h"

#include <inttypes.h>
#include <math.h>
#include <stdio.h>

/* The builtin generators of property tests, and the text of the values they make. Both walk the shape
 * that the compiler emits for a type. */

/* Room for one value of a container, kept apart from the container itself. */
static void *new_slot(const shape *shape) {
    void *slot = calloc(1, (size_t)shape->ops->size + 16);
    if (slot == NULL) sigil_abort_oom();
    return slot;
}

static void free_slot(const shape *shape, void *slot) {
    if (shape->ops->release != NULL) shape->ops->release(slot);
    free(slot);
}

/* Numbers and text */

/* Characters in order of simplicity: letters, digits, the other printable ones, control characters, and
 * then the rest of Unicode without the surrogates. */
static const char simple_chars[] =
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~";
enum { SIMPLE_CHARS = sizeof(simple_chars) - 1, SURROGATES = 0x800, LAST_CHAR = 0x10FFFF - SURROGATES };

static uint32_t choice_to_char(uint64_t choice) {
    if (choice < SIMPLE_CHARS) return (uint8_t)simple_chars[choice];
    if (choice < 127) return (uint32_t)choice - SIMPLE_CHARS; /* 0 to 31 */
    return (uint32_t)(choice < 0xD800 ? choice : choice + SURROGATES);
}

static uint32_t choose_char(void) {
    /* Text that breaks programs: a NUL, line ends, a combining accent, wide and right-to-left characters. */
    static const uint32_t unusual[] = {SIMPLE_CHARS, SIMPLE_CHARS + '\n', SIMPLE_CHARS + '\r', SIMPLE_CHARS + '\t',
                                       0xE9, 0xDF, 0x130, 0x301, 0x5D0, 0x20AC, 0xFEFF - SURROGATES,
                                       0x1F600 - SURROGATES, LAST_CHAR};
    uint64_t fresh = 0;
    if (sigil_choices_are_fresh()) {
        uint64_t kind = sigil_random_up_to(15);
        if (kind < 13) fresh = sigil_random_up_to(kind < 8 ? 61 : SIMPLE_CHARS - 1);
        else if (kind == 13) fresh = unusual[sigil_random_up_to(sizeof(unusual) / sizeof(*unusual) - 1)];
        else fresh = sigil_random_up_to(kind == 14 ? 0x7FF : LAST_CHAR);
    }
    return choice_to_char(sigil_choice(LAST_CHAR, fresh));
}

/* A collection asks before each element whether to go on. The shrinker can then remove one element by
 * removing the choices from its question to the next one. */
typedef struct {
    uint64_t wanted; /* only in a new case */
} element_loop;

static element_loop start_elements(unsigned depth) {
    /* Collections inside collections are smaller, or a case would grow with every level. */
    return (element_loop){sigil_random_up_to(sigil_case_size() >> (depth < 31 ? 2 * depth : 62))};
}

static uint8_t next_element(element_loop *loop) {
    uint8_t goes_on = loop->wanted > 0;
    loop->wanted -= goes_on;
    return (uint8_t)sigil_choice(1, goes_on);
}

static size_t encode_utf8(uint32_t scalar, uint8_t out[4]) {
    if (scalar < 0x80) {
        out[0] = (uint8_t)scalar;
        return 1;
    }
    size_t length = scalar < 0x800 ? 2 : scalar < 0x10000 ? 3 : 4;
    for (size_t index = length - 1; index > 0; --index, scalar >>= 6) out[index] = (uint8_t)(0x80 | (scalar & 0x3F));
    out[0] = (uint8_t)((0xF00 >> length) | scalar);
    return length;
}

/* The elements that a condition requires or refuses come without the question. */
static uint8_t next_limited(element_loop *loop, uint64_t length, const refinement *limits) {
    if (limits == NULL) return next_element(loop);
    if (length < limits->shortest) return 1;
    if (length >= limits->longest) return 0;
    if (loop->wanted > limits->longest - length) loop->wanted = limits->longest - length;
    return next_element(loop);
}

static sigil_string *generate_string(unsigned depth, const refinement *limits) {
    text_buffer text = {0};
    uint64_t length = 0;
    element_loop loop = start_elements(depth);
    while (next_limited(&loop, length, limits)) {
        uint8_t encoded[4];
        size_t size = encode_utf8(choose_char(), encoded);
        sigil_text_add(&text, (const char *)encoded, size);
        ++length;
    }
    sigil_string *value = sigil_string_new((const uint8_t *)(text.bytes == NULL ? "" : text.bytes), text.length, length);
    if (value == NULL) sigil_abort_oom();
    free(text.bytes);
    return value;
}

static double from_bits(uint64_t bits) {
    double value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

/* A whole number, a fraction with few binary digits, a special value, or any finite number, in this order of
 * simplicity. NaN is left out, because no property that uses == holds for it. */
static double choose_float(uint8_t is_float32) {
    static const uint64_t specials64[] = {0x8000000000000000, 0x7FF0000000000000, 0xFFF0000000000000,
                                          0x7FEFFFFFFFFFFFFF, 0xFFEFFFFFFFFFFFFF, 0x0010000000000000,
                                          0x0000000000000001, 0x3CB0000000000000, 0x3FB999999999999A};
    static const uint64_t specials32[] = {0x8000000000000000, 0x7FF0000000000000, 0xFFF0000000000000,
                                          0x47EFFFFFE0000000, 0xC7EFFFFFE0000000, 0x3810000000000000,
                                          0x36A0000000000000, 0x3E80000000000000, 0x3FB99999A0000000};
    enum { SPECIALS = sizeof(specials64) / sizeof(*specials64) };
    const int64_t exact = INT64_C(1) << (is_float32 ? 24 : 53);
    static const uint8_t kinds[] = {0, 0, 0, 1, 1, 2, 3, 3};
    switch (sigil_choice(3, kinds[sigil_random_up_to(7)])) {
        case 0:
            return (double)sigil_choose_integer(-exact, exact);
        case 1: {
            double divisor = (double)(UINT64_C(2) << sigil_choice(9, sigil_random_up_to(9)));
            return (double)sigil_choose_integer(-(exact >> 10), exact >> 10) / divisor;
        }
        case 2:
            return from_bits((is_float32 ? specials32 : specials64)[sigil_choice(SPECIALS - 1, sigil_random_up_to(SPECIALS - 1))]);
        default: {
            /* The exponent nearest to 0 comes first, so that a shrunk number is not a tiny one. */
            int64_t largest = is_float32 ? 126 : 1022;
            uint64_t negative = sigil_choice(1, sigil_random_up_to(1));
            uint64_t exponent = (uint64_t)(sigil_choose_integer(-largest, largest) + 1023);
            uint64_t digits = (UINT64_C(1) << 52) - 1;
            return from_bits(negative << 63 | exponent << 52 | sigil_choice(digits, sigil_random_up_to(digits)));
        }
    }
}

/* Generators */

/* The scalar part of a union holds every small member widened to 64 bits. */
static uint8_t is_widened(shape_kind kind) {
    return kind >= SHAPE_BOOL && kind <= SHAPE_FLOAT32;
}

static void generate_union_member(const shape *member, uint8_t *place, unsigned depth) {
    if (!is_widened(member->kind)) {
        sigil_generate(member, place, depth);
        return;
    }
    uint64_t slot = 0;
    sigil_generate(member, &slot, depth);
    if (member->kind == SHAPE_INT8 || member->kind == SHAPE_INT32) {
        int32_t number = 0;
        int8_t small = 0;
        memcpy(&number, &slot, sizeof(number));
        memcpy(&small, &slot, sizeof(small));
        slot = (uint64_t)(int64_t)(member->kind == SHAPE_INT8 ? small : number);
    } else if (member->kind == SHAPE_CHAR || member->kind == SHAPE_FLOAT32) {
        uint32_t bits;
        memcpy(&bits, &slot, sizeof(bits));
        slot = bits;
    } else {
        slot = *(uint8_t *)&slot;
    }
    memcpy(place, &slot, sizeof(slot));
}

static void *generate_items(const shape *shape, unsigned depth, const refinement *limits) {
    const struct shape *element = shape->parts[0];
    sigil_list *items = sigil_list_new(element->ops, NULL, 0);
    if (items == NULL) sigil_abort_oom();
    element_loop loop = start_elements(depth);
    /* A tuple without a fixed length still has a first element. */
    uint64_t required = shape->kind == SHAPE_ARRAY ? shape->length : shape->kind == SHAPE_VARIADIC_TUPLE;
    for (uint64_t index = 0; index < required || (shape->kind != SHAPE_ARRAY && next_limited(&loop, index, limits)); ++index) {
        void *slot = new_slot(element);
        sigil_generate(element, slot, depth + 1);
        if (!sigil_list_append(items, slot)) sigil_abort_oom();
        free_slot(element, slot);
    }
    return items;
}

static void *generate_set(const shape *shape, unsigned depth) {
    const struct shape *element = shape->parts[0];
    sigil_set *set = sigil_set_new(element->ops, NULL, 0);
    if (set == NULL) sigil_abort_oom();
    element_loop loop = start_elements(depth);
    while (next_element(&loop)) {
        void *slot = new_slot(element);
        sigil_generate(element, slot, depth + 1);
        sigil_set_add(set, slot);
        free_slot(element, slot);
    }
    return set;
}

static void *generate_map(const shape *shape, unsigned depth) {
    const struct shape *key = shape->parts[0], *value = shape->parts[1];
    sigil_map *map = sigil_map_new(key->ops, value->ops, NULL, NULL, 0);
    if (map == NULL) sigil_abort_oom();
    element_loop loop = start_elements(depth);
    while (next_element(&loop)) {
        void *key_slot = new_slot(key), *value_slot = new_slot(value);
        sigil_generate(key, key_slot, depth + 1);
        sigil_generate(value, value_slot, depth + 1);
        if (!sigil_map_set(map, key_slot, value_slot)) sigil_abort_oom();
        free_slot(key, key_slot);
        free_slot(value, value_slot);
    }
    return map;
}

/* An integer of a type with these ends, or of the part of it that a condition leaves. */
static int64_t choose_integer(int64_t low, int64_t high, const refinement *limits) {
    int64_t number;
    uint8_t is_given = sigil_next_suggestion(&number);
    if (limits == NULL) return is_given ? sigil_choose_given_integer(number, low, high) : sigil_choose_integer(low, high);
    /* A smaller factor is a simpler value, so the shrinker moves from one multiple to the next. */
    int64_t factor = is_given ? sigil_choose_given_integer(number / limits->step - (number % limits->step < 0),
                                                           limits->low, limits->high)
                              : sigil_choose_integer(limits->low, limits->high);
    return factor * limits->step + limits->remainder;
}

static double choose_real(uint8_t is_float32, const refinement *limits) {
    if (limits == NULL || !isfinite(limits->high_float - limits->low_float)) return choose_float(is_float32);
    static const uint8_t kinds[] = {0, 0, 0, 0, 0, 0, 1, 2};
    uint64_t kind = sigil_choice(2, kinds[sigil_random_up_to(7)]);
    return kind == 0 ? sigil_draw_float64(limits->low_float, limits->high_float)
                     : kind == 1 ? limits->low_float : limits->high_float;
}

static void generate_any(const shape *shape, void *value, unsigned depth, const refinement *limits) {
    uint8_t *bytes = value;
    switch ((shape_kind)shape->kind) {
        case SHAPE_BOOL: {
            int64_t given = 0;
            *bytes = (uint8_t)sigil_choice(1, sigil_next_suggestion(&given) ? given != 0 : sigil_random_up_to(1));
            break;
        }
        case SHAPE_BYTE:
            *bytes = (uint8_t)choose_integer(0, UINT8_MAX, limits);
            break;
        case SHAPE_INT8:
            *(int8_t *)value = (int8_t)choose_integer(INT8_MIN, INT8_MAX, limits);
            break;
        case SHAPE_INT32:
            *(int32_t *)value = (int32_t)choose_integer(INT32_MIN, INT32_MAX, limits);
            break;
        case SHAPE_INT64:
            *(int64_t *)value = choose_integer(INT64_MIN, INT64_MAX, limits);
            break;
        case SHAPE_CHAR:
            *(uint32_t *)value = choose_char();
            break;
        case SHAPE_FLOAT32:
            *(float *)value = (float)choose_real(1, limits);
            break;
        case SHAPE_FLOAT64:
            *(double *)value = choose_real(0, limits);
            break;
        case SHAPE_STRING:
            *(sigil_string **)value = generate_string(depth, limits);
            break;
        case SHAPE_LIST:
            *(void **)value = generate_items(shape, depth, limits);
            break;
        case SHAPE_ARRAY:
        case SHAPE_VARIADIC_TUPLE: {
            sigil_list *items = generate_items(shape, depth, limits);
            const sigil_type_ops *ops = shape->parts[0]->ops;
            *(void **)value = shape->kind == SHAPE_ARRAY ? (void *)sigil_array_new(ops, items->data, items->length)
                                                         : (void *)sigil_tuple_new(ops, items->data, items->length);
            if (*(void **)value == NULL) sigil_abort_oom();
            sigil_list_release(items);
            break;
        }
        case SHAPE_SET:
            *(void **)value = generate_set(shape, depth);
            break;
        case SHAPE_MAP:
            *(void **)value = generate_map(shape, depth);
            break;
        case SHAPE_TUPLE:
            for (uint64_t part = 0; part < shape->count; ++part) {
                sigil_generate(shape->parts[part], bytes + shape->offsets[part], depth);
            }
            break;
        case SHAPE_OPTION:
            *bytes = (uint8_t)sigil_choice(1, sigil_random_up_to(3) != 0);
            if (*bytes) sigil_generate(shape->parts[0], bytes + shape->offsets[0], depth);
            break;
        case SHAPE_RESULT: {
            uint64_t failed = sigil_choice(1, sigil_random_up_to(2) == 0);
            *bytes = failed == 0;
            sigil_generate(shape->parts[failed], bytes + shape->offsets[failed], depth);
            break;
        }
        case SHAPE_UNION: {
            uint64_t member = sigil_choice(shape->count - 1, sigil_random_up_to(shape->count - 1));
            *bytes = (uint8_t)member;
            generate_union_member(shape->parts[member], bytes + shape->offsets[member], depth);
            break;
        }
        case SHAPE_NATIVE_UNION: {
            uint32_t member = (uint32_t)sigil_choice(shape->count - 1, sigil_random_up_to(shape->count - 1));
            memcpy(bytes, &member, sizeof(member));
            sigil_generate(shape->parts[member], bytes + shape->offsets[member], depth);
            break;
        }
        case SHAPE_NONE:
        case SHAPE_RECORD:
        case SHAPE_CELL:
        case SHAPE_OPAQUE:
            break; /* None has one value; the analyzer refuses the others */
    }
}

/* After this many refused values the condition is one that a random value almost never satisfies. */
enum { MOST_ATTEMPTS = 10000 };

void sigil_generate(const shape *shape, void *value, unsigned depth) {
    const refinement *condition = shape->refinement;
    if (condition == NULL) {
        generate_any(shape, value, depth, NULL);
        return;
    }
    uint64_t mark = sigil_choices_mark();
    uint64_t before = sigil_grow_values(0);
    sigil_grow_values(before);
    uint8_t is_empty = condition->low > condition->high || condition->low_float > condition->high_float ||
                       condition->shortest > condition->longest;
    for (uint64_t attempt = 1;; ++attempt) {
        if (is_empty) sigil_no_valid_value(condition->name, condition->condition, 0);
        generate_any(shape, value, attempt < 100 ? depth : 0, condition);
        if (condition->holds(value)) break;
        if (shape->ops->release != NULL) shape->ops->release(value);
        memset(value, 0, (size_t)shape->ops->size);
        sigil_choices_reject(mark);
        if (attempt == MOST_ATTEMPTS || sigil_refused_too_long()) {
            sigil_no_valid_value(condition->name, condition->condition, attempt);
        }
        /* The first cases, and collections inside others, can be too small for the condition. */
        sigil_grow_values(attempt > before ? attempt : before);
    }
    sigil_grow_values(before);
}

/* A builtin generator of one parameter. */
void sigil_property_generate(const shape *shape, void *value) {
    sigil_generate(shape, value, 0);
}

/* Text */

void sigil_text_add(text_buffer *text, const char *bytes, size_t length) {
    if (text->capacity - text->length < length) {
        text->capacity = 2 * text->capacity + length + 32;
        text->bytes = realloc(text->bytes, text->capacity);
        if (text->bytes == NULL) sigil_abort_oom();
    }
    memcpy(text->bytes + text->length, bytes, length);
    text->length += length;
}

static void add(text_buffer *text, const char *word) {
    sigil_text_add(text, word, strlen(word));
}

static void show_char(uint32_t scalar, text_buffer *text) {
    static const struct {
        uint32_t scalar;
        const char *escape;
    } escapes[] = {{'\'', "\\'"}, {'\\', "\\\\"}, {'\n', "\\n"}, {'\r', "\\r"}, {'\t', "\\t"}, {0, "\\0"}};
    for (size_t index = 0; index < sizeof(escapes) / sizeof(*escapes); ++index) {
        if (escapes[index].scalar == scalar) {
            add(text, escapes[index].escape);
            return;
        }
    }
    /* What a reader could not tell apart is written as its number: controls, marks and invisible characters. */
    if (scalar < 0x20 || (scalar >= 0x7F && scalar <= 0xA0) || scalar == 0xAD || (scalar >= 0x300 && scalar <= 0x36F) ||
        (scalar >= 0x2000 && scalar <= 0x200F) || (scalar >= 0x2028 && scalar <= 0x202F) || scalar == 0xFEFF ||
        (scalar >= 0xE000 && scalar <= 0xF8FF) || scalar >= 0xF0000) {
        char number[16];
        snprintf(number, sizeof(number), "\\u{%" PRIX32 "}", scalar);
        add(text, number);
        return;
    }
    uint8_t encoded[4];
    size_t size = encode_utf8(scalar, encoded);
    sigil_text_add(text, (const char *)encoded, size);
}

static void show_string(const sigil_string *value, text_buffer *text) {
    add(text, "'");
    uint32_t scalar;
    uint64_t offset = 0;
    while ((offset = sigil_string_next_scalar(value, offset, &scalar)) != 0) show_char(scalar, text);
    add(text, "'");
}

static void show_items(const shape *element, const uint8_t *data, uint64_t length, const char *open, const char *close,
                       text_buffer *text) {
    add(text, open);
    for (uint64_t index = 0; index < length; ++index) {
        if (index > 0) add(text, ", ");
        sigil_show(element, data + index * element->ops->size, text);
    }
    add(text, close);
}

static void show_map(const shape *shape, const sigil_map *map, text_buffer *text) {
    const struct shape *key = shape->parts[0], *value = shape->parts[1];
    sigil_list *keys = sigil_map_keys(map), *values = sigil_map_values(map);
    add(text, "{");
    for (uint64_t index = 0; index < keys->length; ++index) {
        if (index > 0) add(text, ", ");
        sigil_show(key, sigil_list_at(keys, index), text);
        add(text, ": ");
        sigil_show(value, sigil_list_at(values, index), text);
    }
    add(text, "}");
    sigil_list_release(keys);
    sigil_list_release(values);
}

static void show_set(const shape *shape, const sigil_set *set, text_buffer *text) {
    const struct shape *element = shape->parts[0];
    add(text, "{");
    for (uint64_t index = 0; index < sigil_set_len(set); ++index) {
        void *slot = new_slot(element);
        if (index > 0) add(text, ", ");
        if (sigil_set_get(set, index, slot)) sigil_show(element, slot, text);
        free_slot(element, slot);
    }
    add(text, "}");
}

static void show_parts(const shape *shape, const uint8_t *bytes, text_buffer *text) {
    uint8_t is_record = shape->kind == SHAPE_RECORD;
    if (is_record) add(text, shape->name);
    add(text, is_record ? " { " : "(");
    for (uint64_t part = 0; part < shape->count; ++part) {
        if (part > 0) add(text, ", ");
        if (is_record) {
            add(text, shape->field_names[part]);
            add(text, ": ");
        }
        sigil_show(shape->parts[part], bytes + shape->offsets[part], text);
    }
    add(text, is_record ? " }" : shape->count == 1 ? ",)" : ")");
}

/* As a literal of its type; infinity has none, so it is a cast. */
static void show_float(double value, uint8_t is_float32, text_buffer *text) {
    char number[SIGIL_FLOAT_TEXT_SIZE];
    sigil_float_text(number, value, is_float32);
    if (value - value != 0) {
        add(text, is_float32 ? "float32('" : "float64('");
        add(text, number);
        add(text, "')");
        return;
    }
    add(text, number);
    if (number[strcspn(number, ".e")] == '\0') add(text, ".0");
}

static const char *written_name(const shape *shape) {
    return shape->refinement == NULL ? shape->name : shape->refinement->name;
}

/* Only a literal of a scalar becomes a value of a refinement type by itself. */
static uint8_t needs_conversion(const shape *shape, const void *value) {
    if (shape->refinement == NULL) return 0;
    if (shape->kind == SHAPE_FLOAT32) return !isfinite(*(const float *)value);
    if (shape->kind == SHAPE_FLOAT64) return !isfinite(*(const double *)value);
    return shape->kind == SHAPE_BYTE || shape->kind >= SHAPE_LIST;
}

/* In a union a bare number could be another member, so its type goes with it. */
static void show_union_member(const shape *member, const uint8_t *place, text_buffer *text) {
    uint8_t is_float = member->kind == SHAPE_FLOAT32 || member->kind == SHAPE_FLOAT64;
    double number = member->kind == SHAPE_FLOAT32 ? *(const float *)place : is_float ? *(const double *)place : 0;
    uint8_t needs_type = (member->kind >= SHAPE_INT8 && member->kind <= SHAPE_INT64) || (is_float && number - number == 0);
    if (needs_conversion(member, place)) needs_type = 0;
    if (needs_type) {
        add(text, written_name(member));
        add(text, "(");
    }
    sigil_show(member, place, text);
    if (needs_type) add(text, ")");
}

static void show_number(int64_t number, text_buffer *text) {
    char digits[24];
    snprintf(digits, sizeof(digits), "%" PRId64, number);
    add(text, digits);
}

static void show_any(const shape *shape, const void *value, text_buffer *text) {
    const uint8_t *bytes = value;
    switch ((shape_kind)shape->kind) {
        case SHAPE_OPAQUE:
            add(text, shape->name);
            break;
        case SHAPE_NONE:
            add(text, "None");
            break;
        case SHAPE_BOOL:
            add(text, *bytes & 1 ? "true" : "false");
            break;
        case SHAPE_BYTE:
            add(text, "byte(");
            show_number(*bytes, text);
            add(text, ")");
            break;
        case SHAPE_INT8:
            show_number(*(const int8_t *)value, text);
            break;
        case SHAPE_INT32:
            show_number(*(const int32_t *)value, text);
            break;
        case SHAPE_INT64:
            show_number(*(const int64_t *)value, text);
            break;
        case SHAPE_CHAR:
            add(text, "c'");
            show_char(*(const uint32_t *)value, text);
            add(text, "'");
            break;
        case SHAPE_FLOAT32:
            show_float(*(const float *)value, 1, text);
            break;
        case SHAPE_FLOAT64:
            show_float(*(const double *)value, 0, text);
            break;
        case SHAPE_STRING:
            show_string(*(sigil_string *const *)value, text);
            break;
        case SHAPE_LIST:
        case SHAPE_VARIADIC_TUPLE: {
            /* A tuple without a fixed length is a list inside; see tuples.c. */
            const sigil_list *list = *(sigil_list *const *)value;
            uint8_t is_list = shape->kind == SHAPE_LIST;
            show_items(shape->parts[0], list->data, list->length, is_list ? "[" : "(",
                       is_list ? "]" : list->length == 1 ? ",)" : ")", text);
            break;
        }
        case SHAPE_ARRAY: {
            const sigil_array *array = *(sigil_array *const *)value;
            void *slot = new_slot(shape->parts[0]);
            add(text, "![");
            for (uint64_t index = 0; index < shape->length; ++index) {
                if (index > 0) add(text, ", ");
                sigil_array_get(array, index, slot);
                sigil_show(shape->parts[0], slot, text);
                if (shape->parts[0]->ops->release != NULL) shape->parts[0]->ops->release(slot);
            }
            add(text, "]");
            free(slot);
            break;
        }
        case SHAPE_SET:
            show_set(shape, *(sigil_set *const *)value, text);
            break;
        case SHAPE_MAP:
            show_map(shape, *(sigil_map *const *)value, text);
            break;
        case SHAPE_TUPLE:
        case SHAPE_RECORD:
            show_parts(shape, bytes, text);
            break;
        case SHAPE_CELL:
            sigil_show(shape->parts[0], (*(sigil_enum *const *)value)->fields, text);
            break;
        case SHAPE_ENUM: {
            const sigil_enum *cell = *(sigil_enum *const *)value;
            const struct shape *variant = shape->parts[cell->tag];
            add(text, shape->name);
            add(text, ".");
            add(text, shape->field_names[cell->tag]);
            for (uint64_t field = 0; field < variant->count; ++field) {
                add(text, field == 0 ? " { " : ", ");
                add(text, variant->field_names[field]);
                add(text, ": ");
                sigil_show(variant->parts[field], cell->fields + variant->offsets[field], text);
            }
            if (variant->count > 0) add(text, " }");
            break;
        }
        case SHAPE_OPTION:
            if (*bytes & 1) sigil_show(shape->parts[0], bytes + shape->offsets[0], text);
            else add(text, "None");
            break;
        case SHAPE_RESULT: {
            uint8_t failed = !(*bytes & 1);
            add(text, failed ? "Err(" : "Ok(");
            sigil_show(shape->parts[failed], bytes + shape->offsets[failed], text);
            add(text, ")");
            break;
        }
        case SHAPE_UNION:
        case SHAPE_NATIVE_UNION: {
            uint32_t member;
            if (shape->kind == SHAPE_NATIVE_UNION) {
                memcpy(&member, bytes, sizeof(member));
            } else {
                member = *bytes;
            }
            /* Keep the original property failure visible even if the value is malformed. */
            if (member >= shape->count) {
                add(text, "<invalid union tag ");
                show_number(member, text);
                add(text, ">");
                break;
            }
            /* On a little-endian machine a small member starts at its widened copy. */
            show_union_member(shape->parts[member], bytes + shape->offsets[member], text);
            break;
        }
    }
}

void sigil_show(const shape *shape, const void *value, text_buffer *text) {
    uint8_t converts = needs_conversion(shape, value);
    if (converts) {
        add(text, shape->refinement->name);
        add(text, "(");
    }
    show_any(shape, value, text);
    if (converts) add(text, ")");
}
