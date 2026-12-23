#include "lists_internal.h"

#include <stdio.h>

struct sigil_string {
    uint8_t *bytes;
    uint64_t byte_length;
    uint64_t scalar_length;
    uint64_t refcount;
    uint8_t owns_bytes;
};

typedef struct SigilStringAllocation {
    char *value;
    struct SigilStringAllocation *next;
} SigilStringAllocation;

static SigilStringAllocation *allocations;
static int cleanup_registered;

static void cleanup_strings(void) {
    while (allocations != NULL) {
        SigilStringAllocation *allocation = allocations;
        allocations = allocation->next;
        free(allocation->value);
        free(allocation);
    }
}

char *sigil_string_alloc(size_t size) {
    char *value = malloc(size);
    SigilStringAllocation *allocation;
    if (value == NULL) sigil_abort_oom();
    allocation = malloc(sizeof(*allocation));
    if (allocation == NULL) {
        free(value);
        sigil_abort_oom();
    }
    allocation->value = value;
    allocation->next = allocations;
    allocations = allocation;
    if (!cleanup_registered) {
        atexit(cleanup_strings);
        cleanup_registered = 1;
    }
    return value;
}

char *sigil_string_realloc(char *value, size_t size) {
    SigilStringAllocation *allocation = allocations;
    while (allocation != NULL && allocation->value != value) allocation = allocation->next;
    char *grown = realloc(value, size);
    if (grown == NULL) sigil_abort_oom();
    if (allocation != NULL) allocation->value = grown;
    return grown;
}

static int decode_scalar(const uint8_t *bytes, uint64_t length, uint64_t *offset, uint32_t *scalar) {
    uint8_t first;
    uint32_t value;
    uint64_t remaining;
    if (*offset >= length) return 0;
    first = bytes[(*offset)++];
    if (first < 0x80) {
        *scalar = first;
        return 1;
    }
    if (first >= 0xC2 && first <= 0xDF) {
        value = first & 0x1F;
        remaining = 1;
    } else if (first >= 0xE0 && first <= 0xEF) {
        value = first & 0x0F;
        remaining = 2;
    } else if (first >= 0xF0 && first <= 0xF4) {
        value = first & 0x07;
        remaining = 3;
    } else {
        return -1;
    }
    if (*offset + remaining > length) return -1;
    for (uint64_t index = 0; index < remaining; index++) {
        uint8_t next = bytes[(*offset)++];
        if ((next & 0xC0) != 0x80) return -1;
        value = (value << 6) | (next & 0x3F);
    }
    if ((remaining == 2 && value < 0x800) || (remaining == 3 && value < 0x10000) || value > 0x10FFFF ||
        (value >= 0xD800 && value <= 0xDFFF)) {
        return -1;
    }
    *scalar = value;
    return 1;
}

static uint64_t count_scalars(const uint8_t *bytes, uint64_t length) {
    uint64_t offset = 0;
    uint64_t count = 0;
    uint32_t scalar;
    while (offset < length) {
        uint64_t before = offset;
        int status = decode_scalar(bytes, length, &offset, &scalar);
        if (status < 0) return UINT64_MAX;
        if (offset == before) return UINT64_MAX;
        count++;
    }
    return count;
}

static sigil_string *string_handle(uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length, uint8_t owns_bytes) {
    sigil_string *value = malloc(sizeof(*value));
    if (value == NULL) {
        if (owns_bytes) free(bytes);
        sigil_abort_oom();
    }
    value->bytes = bytes;
    value->byte_length = byte_length;
    value->scalar_length = scalar_length;
    value->refcount = 1;
    value->owns_bytes = owns_bytes;
    return value;
}

sigil_string *sigil_string_new(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length) {
    uint8_t *copy = NULL;
    if (byte_length > SIZE_MAX) sigil_abort_oom();
    if (byte_length > 0) {
        copy = malloc((size_t)byte_length);
        if (copy == NULL) sigil_abort_oom();
        memcpy(copy, bytes, (size_t)byte_length);
    }
    if (scalar_length == UINT64_MAX) scalar_length = count_scalars(copy, byte_length);
    return string_handle(copy, byte_length, scalar_length, 1);
}

sigil_string *sigil_string_new_static(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length) {
    return string_handle((uint8_t *)bytes, byte_length, scalar_length, 0);
}

sigil_string *sigil_string_from_input(const uint8_t *bytes, uint64_t byte_length) {
    if (byte_length > (SIZE_MAX - 1) / 3) sigil_abort_oom();
    uint8_t *normalized = malloc((size_t)(byte_length * 3 + 1));
    uint64_t input = 0;
    uint64_t output = 0;
    uint64_t scalars = 0;
    if (normalized == NULL) sigil_abort_oom();
    while (input < byte_length) {
        uint64_t before = input;
        uint32_t scalar;
        int status = decode_scalar(bytes, byte_length, &input, &scalar);
        if (status < 0) {
            input = before + 1;
            scalar = 0xFFFD;
        }
        if (scalar <= 0x7F) normalized[output++] = (uint8_t)scalar;
        else if (scalar <= 0x7FF) {
            normalized[output++] = (uint8_t)(0xC0 | (scalar >> 6));
            normalized[output++] = (uint8_t)(0x80 | (scalar & 0x3F));
        } else if (scalar <= 0xFFFF) {
            normalized[output++] = (uint8_t)(0xE0 | (scalar >> 12));
            normalized[output++] = (uint8_t)(0x80 | ((scalar >> 6) & 0x3F));
            normalized[output++] = (uint8_t)(0x80 | (scalar & 0x3F));
        } else {
            normalized[output++] = (uint8_t)(0xF0 | (scalar >> 18));
            normalized[output++] = (uint8_t)(0x80 | ((scalar >> 12) & 0x3F));
            normalized[output++] = (uint8_t)(0x80 | ((scalar >> 6) & 0x3F));
            normalized[output++] = (uint8_t)(0x80 | (scalar & 0x3F));
        }
        scalars++;
    }
    sigil_string *result = string_handle(normalized, output, scalars, 1);
    return result;
}

/* Returns NULL, and the offset of the first bad byte, when the bytes are not UTF-8. */
sigil_string *sigil_string_from_utf8(const uint8_t *bytes, uint64_t byte_length, uint64_t *bad_offset) {
    uint64_t offset = 0;
    uint64_t scalars = 0;
    while (offset < byte_length) {
        uint64_t before = offset;
        uint32_t scalar;
        if (decode_scalar(bytes, byte_length, &offset, &scalar) < 0) {
            *bad_offset = before;
            return NULL;
        }
        scalars++;
    }
    return sigil_string_new(bytes, byte_length, scalars);
}

/* io.decode_utf8 of std.io: `bytes` is a list[byte], and invalid UTF-8 becomes U+FFFD. */
sigil_string *sigil_string_decode_utf8(const sigil_list *bytes) {
    return sigil_string_from_input(bytes->data, bytes->length);
}

/* io.encode_utf8 of std.io; `ops` describes byte. */
sigil_list *sigil_string_encode_utf8(const sigil_string *value, const sigil_type_ops *ops) {
    sigil_list *bytes = sigil_list_new(ops, value->bytes, value->byte_length);
    if (bytes == NULL) sigil_abort_oom();
    return bytes;
}

sigil_string *sigil_string_from_scalar(uint32_t scalar) {
    uint8_t bytes[4];
    uint64_t length;
    if (scalar <= 0x7F) {
        bytes[0] = (uint8_t)scalar;
        length = 1;
    } else if (scalar <= 0x7FF) {
        bytes[0] = (uint8_t)(0xC0 | (scalar >> 6));
        bytes[1] = (uint8_t)(0x80 | (scalar & 0x3F));
        length = 2;
    } else if (scalar <= 0xFFFF) {
        bytes[0] = (uint8_t)(0xE0 | (scalar >> 12));
        bytes[1] = (uint8_t)(0x80 | ((scalar >> 6) & 0x3F));
        bytes[2] = (uint8_t)(0x80 | (scalar & 0x3F));
        length = 3;
    } else {
        bytes[0] = (uint8_t)(0xF0 | (scalar >> 18));
        bytes[1] = (uint8_t)(0x80 | ((scalar >> 12) & 0x3F));
        bytes[2] = (uint8_t)(0x80 | ((scalar >> 6) & 0x3F));
        bytes[3] = (uint8_t)(0x80 | (scalar & 0x3F));
        length = 4;
    }
    return sigil_string_new(bytes, length, 1);
}

uint8_t sigil_string_to_scalar(const sigil_string *value, uint32_t *scalar) {
    if (value == NULL || value->scalar_length != 1 || scalar == NULL) return 0;
    return sigil_string_scalar_at(value, 0, scalar);
}

void sigil_string_retain(sigil_string *value) {
    if (value != NULL) value->refcount++;
}

void sigil_string_release(sigil_string *value) {
    if (value == NULL || value->refcount == 0 || --value->refcount != 0) return;
    if (value->owns_bytes) free(value->bytes);
    free(value);
}

uint64_t sigil_string_byte_length(const sigil_string *value) { return value == NULL ? 0 : value->byte_length; }

const uint8_t *sigil_string_bytes(const sigil_string *value) { return value == NULL ? NULL : value->bytes; }

char *sigil_string_to_cstr(const sigil_string *value) {
    uint64_t length = sigil_string_byte_length(value);
    if (length == SIZE_MAX) sigil_abort_oom();
    char *copy = malloc((size_t)length + 1);
    if (copy == NULL) sigil_abort_oom();
    if (length > 0) memcpy(copy, sigil_string_bytes(value), (size_t)length);
    copy[length] = '\0';
    return copy;
}

uint64_t sigil_string_scalar_length(const sigil_string *value) { return value == NULL ? 0 : value->scalar_length; }

uint64_t sigil_string_next_scalar(const sigil_string *value, uint64_t byte_offset, uint32_t *scalar) {
    if (value == NULL || scalar == NULL) return 0;
    if (decode_scalar(value->bytes, value->byte_length, &byte_offset, scalar) != 1) return 0;
    return byte_offset;
}

uint8_t sigil_string_scalar_at(const sigil_string *value, uint64_t index, uint32_t *scalar) {
    uint64_t offset = 0;
    if (value == NULL || scalar == NULL || index >= value->scalar_length) return 0;
    for (uint64_t current = 0; current <= index; current++) {
        if (decode_scalar(value->bytes, value->byte_length, &offset, scalar) <= 0) return 0;
    }
    return 1;
}

uint8_t sigil_string_equals(const sigil_string *left, const sigil_string *right) {
    if (left == NULL || right == NULL) return left == right;
    return left->byte_length == right->byte_length &&
           memcmp(left->bytes, right->bytes, (size_t)left->byte_length) == 0;
}

/* The byte order of UTF-8 is the order of its code points. */
int32_t sigil_string_compare(const sigil_string *left, const sigil_string *right) {
    uint64_t left_length = sigil_string_byte_length(left);
    uint64_t right_length = sigil_string_byte_length(right);
    uint64_t shared = left_length < right_length ? left_length : right_length;
    int order = shared == 0 || left == right ? 0 : memcmp(left->bytes, right->bytes, (size_t)shared);
    return order != 0 ? order : (left_length > right_length) - (left_length < right_length);
}

uint8_t sigil_string_contains(const sigil_string *text, const sigil_string *needle) {
    uint64_t length = sigil_string_byte_length(text);
    uint64_t size = sigil_string_byte_length(needle);
    if (size == 0) return 1;
    if (size > length) return 0;
    for (uint64_t index = 0; index <= length - size; ++index) {
        if (memcmp(text->bytes + index, needle->bytes, (size_t)size) == 0) return 1;
    }
    return 0;
}

uint64_t sigil_string_hash(const sigil_string *value) {
    uint64_t hash = 1469598103934665603ULL;
    if (value == NULL) return 0;
    for (uint64_t index = 0; index < value->byte_length; index++) {
        hash ^= value->bytes[index];
        hash *= 1099511628211ULL;
    }
    return hash;
}

sigil_string *sigil_string_concat(const sigil_string *const *values, uint64_t count) {
    uint64_t bytes = 0;
    uint64_t scalars = 0;
    for (uint64_t index = 0; index < count; index++) {
        if (values[index] == NULL || bytes > UINT64_MAX - values[index]->byte_length ||
            scalars > UINT64_MAX - values[index]->scalar_length) {
            return NULL;
        }
        bytes += values[index]->byte_length;
        scalars += values[index]->scalar_length;
    }
    if (bytes > SIZE_MAX) sigil_abort_oom();
    uint8_t *joined = malloc((size_t)(bytes == 0 ? 1 : bytes));
    uint64_t offset = 0;
    if (joined == NULL) sigil_abort_oom();
    for (uint64_t index = 0; index < count; index++) {
        memcpy(joined + offset, values[index]->bytes, (size_t)values[index]->byte_length);
        offset += values[index]->byte_length;
    }
    return string_handle(joined, bytes, scalars, 1);
}

/* UTF-8 text never matches inside a scalar value, so byte positions found here are scalar boundaries. */
static const uint8_t *find_bytes(const uint8_t *bytes, uint64_t length, const sigil_string *text) {
    if (text->byte_length == 0) return bytes;
    while (length >= text->byte_length) {
        const uint8_t *start = memchr(bytes, text->bytes[0], (size_t)(length - text->byte_length + 1));
        if (start == NULL) return NULL;
        if (memcmp(start, text->bytes, (size_t)text->byte_length) == 0) return start;
        length -= (uint64_t)(start - bytes) + 1;
        bytes = start + 1;
    }
    return NULL;
}

uint8_t sigil_string_starts_with(const sigil_string *value, const sigil_string *text) {
    return text->byte_length == 0 || (text->byte_length <= value->byte_length &&
                                      memcmp(value->bytes, text->bytes, (size_t)text->byte_length) == 0);
}

uint8_t sigil_string_ends_with(const sigil_string *value, const sigil_string *text) {
    return text->byte_length == 0 ||
           (text->byte_length <= value->byte_length &&
            memcmp(value->bytes + (value->byte_length - text->byte_length), text->bytes, (size_t)text->byte_length) == 0);
}

int64_t sigil_string_find(const sigil_string *value, const sigil_string *text) {
    if (text->byte_length == 0) return 0;
    const uint8_t *start = find_bytes(value->bytes, value->byte_length, text);
    return start == NULL ? -1 : (int64_t)count_scalars(value->bytes, (uint64_t)(start - value->bytes));
}

sigil_list *sigil_string_split(const sigil_string *value, const sigil_string *separator, const sigil_type_ops *ops) {
    if (separator->byte_length == 0) return NULL;
    sigil_list *parts = sigil_list_new(ops, NULL, 0);
    if (parts == NULL) sigil_abort_oom();
    const uint8_t *bytes = value->bytes;
    uint64_t length = value->byte_length;
    const uint8_t *next;
    do {
        next = find_bytes(bytes, length, separator);
        uint64_t size = next == NULL ? length : (uint64_t)(next - bytes);
        sigil_string *part = sigil_string_new(bytes, size, UINT64_MAX);
        if (!sigil_list_append(parts, &part)) sigil_abort_oom();
        sigil_string_release(part);
        if (next != NULL) {
            bytes = next + separator->byte_length;
            length -= size + separator->byte_length;
        }
    } while (next != NULL);
    return parts;
}

sigil_string *sigil_string_replace(const sigil_string *value, const sigil_string *old, const sigil_string *replacement) {
    if (old->byte_length == 0) return NULL;
    uint64_t count = 0;
    const uint8_t *bytes = value->bytes;
    uint64_t length = value->byte_length;
    for (const uint8_t *next; (next = find_bytes(bytes, length, old)) != NULL; ++count) {
        length -= (uint64_t)(next - bytes) + old->byte_length;
        bytes = next + old->byte_length;
    }
    uint64_t kept = value->byte_length - count * old->byte_length;
    if (replacement->byte_length != 0 && count > (SIZE_MAX - kept) / replacement->byte_length) sigil_abort_oom();
    uint64_t total = kept + count * replacement->byte_length;
    uint8_t *result = malloc((size_t)(total == 0 ? 1 : total));
    if (result == NULL) sigil_abort_oom();
    uint8_t *target = result;
    bytes = value->bytes;
    length = value->byte_length;
    for (uint64_t index = 0; index < count; ++index) {
        uint64_t size = (uint64_t)(find_bytes(bytes, length, old) - bytes);
        memcpy(target, bytes, (size_t)size);
        target += size;
        if (replacement->byte_length != 0) memcpy(target, replacement->bytes, (size_t)replacement->byte_length);
        target += replacement->byte_length;
        bytes += size + old->byte_length;
        length -= size + old->byte_length;
    }
    if (length != 0) memcpy(target, bytes, (size_t)length);
    uint64_t scalars = value->scalar_length - count * old->scalar_length + count * replacement->scalar_length;
    return string_handle(result, total, scalars, 1);
}

/* The Unicode White_Space property. */
static int is_white_space(uint32_t scalar) {
    return (scalar >= 0x09 && scalar <= 0x0D) || scalar == 0x20 || scalar == 0x85 || scalar == 0xA0 ||
           scalar == 0x1680 || (scalar >= 0x2000 && scalar <= 0x200A) || scalar == 0x2028 || scalar == 0x2029 ||
           scalar == 0x202F || scalar == 0x205F || scalar == 0x3000;
}

sigil_string *sigil_string_trim(const sigil_string *value) {
    uint64_t start = 0;
    uint64_t end = 0;
    uint64_t offset = 0;
    uint32_t scalar;
    uint8_t found = 0;
    while (decode_scalar(value->bytes, value->byte_length, &offset, &scalar) > 0) {
        if (is_white_space(scalar)) {
            if (!found) start = offset;
        } else {
            found = 1;
            end = offset;
        }
    }
    return found ? sigil_string_new(value->bytes + start, end - start, UINT64_MAX) : sigil_string_new(NULL, 0, 0);
}

sigil_string *sigil_string_join(const sigil_string *separator, const sigil_list *parts) {
    uint64_t length = sigil_list_len(parts);
    if (length == 0) return sigil_string_new(NULL, 0, 0);
    if (length > SIZE_MAX / (2 * sizeof(sigil_string *))) sigil_abort_oom();
    const sigil_string **pieces = malloc((size_t)(length * 2 - 1) * sizeof(*pieces));
    if (pieces == NULL) sigil_abort_oom();
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) pieces[index * 2 - 1] = separator;
        pieces[index * 2] = *(sigil_string *const *)sigil_list_at(parts, index);
    }
    sigil_string *joined = sigil_string_concat(pieces, length * 2 - 1);
    free(pieces);
    return joined;
}
