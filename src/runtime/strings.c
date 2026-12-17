#include "runtime_internal.h"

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
