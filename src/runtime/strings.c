#if defined(__GNUC__) && !defined(__clang__)
/* A program without --optimize has a runtime without optimizations, and text operations are most of its cost. */
#pragma GCC optimize("O2", "no-strict-aliasing", "wrapv")
#endif
#include "containers_internal.h"
#include "hash.h"
#include "unicode.h"

#include <stdio.h>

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
    /* A word without a byte of 0x80 or above has eight characters. */
    while (offset + sizeof(uint64_t) <= length) {
        uint64_t word;
        memcpy(&word, bytes + offset, sizeof(word));
        if (word & UINT64_C(0x8080808080808080)) break;
        offset += sizeof(uint64_t);
        count += sizeof(uint64_t);
    }
    while (offset < length) {
        uint64_t start = offset;
        while (offset < length && bytes[offset] < 0x80) ++offset;
        count += offset - start;
        if (offset == length) break;
        uint64_t before = offset;
        int status = decode_scalar(bytes, length, &offset, &scalar);
        if (status < 0) return UINT64_MAX;
        if (offset == before) return UINT64_MAX;
        count++;
    }
    return count;
}

static sigil_string *string_handle(uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length,
                                   sigil_bytes_storage storage) {
    sigil_string *value = malloc(sizeof(*value));
    if (value == NULL) {
        sigil_abort_oom();
    }
    value->bytes = bytes;
    value->byte_length = byte_length;
    value->scalar_length = scalar_length;
    value->refcount = 1;
    value->storage = (uint8_t)storage;
    return value;
}

/* A text whose bytes the caller writes, before anything reads it. */
sigil_string *sigil_string_unwritten(uint64_t byte_length, uint64_t scalar_length) {
    if (byte_length > SIZE_MAX - sizeof(sigil_string)) sigil_abort_oom();
    /* The bytes follow the handle, so that a text is one allocation. An empty text has an address too, because memcpy and
     * memcmp take no null pointer, not even for zero bytes. */
    sigil_string *value = malloc(sizeof(*value) + (size_t)byte_length);
    if (value == NULL) sigil_abort_oom();
    *value = (sigil_string){(uint8_t *)(value + 1), byte_length, scalar_length, 1, SIGIL_BYTES_INSIDE};
    return value;
}

sigil_string *sigil_string_new(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length) {
    sigil_string *value = sigil_string_unwritten(byte_length, scalar_length);
    if (byte_length > 0) memcpy(value->bytes, bytes, (size_t)byte_length);
    if (scalar_length == UINT64_MAX) value->scalar_length = count_scalars(value->bytes, byte_length);
    return value;
}

/* Decode the bytes to measure the scalar length. */
sigil_string *sigil_string_measured(const uint8_t *bytes, uint64_t byte_length) {
    return sigil_string_new(bytes, byte_length, UINT64_MAX);
}

sigil_string *sigil_string_new_static(const uint8_t *bytes, uint64_t byte_length, uint64_t scalar_length) {
    return string_handle((uint8_t *)bytes, byte_length, scalar_length, SIGIL_BYTES_STATIC);
}

/* A literal is a constant with the count zero, which generated code uses as it is. A sanitized build has this function
 * in between, so that a missing or an extra release of a literal is found there as for any other text. */
sigil_string *sigil_string_literal(const sigil_string *constant) {
    return sigil_string_new_static(constant->bytes, constant->byte_length, constant->scalar_length);
}

sigil_string *sigil_string_from_input(const uint8_t *bytes, uint64_t byte_length) {
    uint64_t bad_offset;
    sigil_string *valid = sigil_string_from_utf8(bytes, byte_length, &bad_offset);
    if (valid != NULL) return valid;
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
        output = (uint64_t)(sigil_utf8_write(normalized + output, scalar) - normalized);
        scalars++;
    }
    uint8_t *packed = realloc(normalized, (size_t)output);
    return string_handle(packed != NULL ? packed : normalized, output, scalars, SIGIL_BYTES_APART);
}

/* Returns NULL, and the offset of the first bad byte, when the bytes are not UTF-8. */
sigil_string *sigil_string_from_utf8(const uint8_t *bytes, uint64_t byte_length, uint64_t *bad_offset) {
    uint64_t offset = 0;
    uint64_t scalars = 0;
    while (offset < byte_length) {
        if (bytes[offset] < 0x80) {
            ++offset;
            ++scalars;
            continue;
        }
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

/* from_utf8_lossy of std.formats.encoding: `bytes` is a list[byte], and invalid UTF-8 becomes U+FFFD. */
sigil_string *sigil_string_decode_utf8(const sigil_list *bytes) {
    return sigil_string_from_input(bytes->data, bytes->length);
}

/* text_between of std.formats.csv, which stays inside the list. */
sigil_string *sigil_string_decode_part(const sigil_list *bytes, int64_t start, int64_t end) {
    return sigil_string_from_input(bytes->data + start, (uint64_t)(end - start));
}

/* utf8 of std.formats.encoding; `ops` describes byte. */
sigil_list *sigil_string_encode_utf8(const sigil_string *value, const sigil_type_ops *ops) {
    sigil_list *bytes = sigil_list_new(ops, value->bytes, value->byte_length);
    if (bytes == NULL) sigil_abort_oom();
    return bytes;
}

sigil_string *sigil_string_from_scalar(uint32_t scalar) {
    uint8_t bytes[4];
    uint64_t length = (uint64_t)(sigil_utf8_write(bytes, scalar) - bytes);
    return sigil_string_new(bytes, length, 1);
}

/* The decimal digits of `value`, written so that they end at `end`. Return where they start. */
static uint8_t *integer_digits(int64_t value, uint8_t *end) {
    uint8_t *start = end;
    /* Unsigned subtraction also represents the magnitude of INT64_MIN. */
    uint64_t magnitude = value < 0 ? UINT64_C(0) - (uint64_t)value : (uint64_t)value;
    do {
        *--start = (uint8_t)('0' + magnitude % 10);
        magnitude /= 10;
    } while (magnitude != 0);
    if (value < 0) *--start = '-';
    return start;
}

#define SIGIL_INTEGER_BYTES (sizeof("-9223372036854775808") - 1)

static sigil_string *format_integer(int64_t value) {
    uint8_t text[SIGIL_INTEGER_BYTES];
    uint8_t *start = integer_digits(value, text + sizeof text);
    uint64_t length = (uint64_t)(text + sizeof text - start);
    return sigil_string_new(start, length, length);
}

sigil_string *sigil_format_i32(int32_t value) {
    return format_integer(value);
}

sigil_string *sigil_format_i64(int64_t value) {
    return format_integer(value);
}

/* The words that generated code reserves for one integer of an interpolation. */
#define SIGIL_INTEGER_PIECE_WORDS 8

/* An integer of an interpolation, as a text in storage of the caller that lives until the concatenation reads it. The
 * count zero keeps it out of reference counting, as for a literal. */
sigil_string *sigil_integer_piece(int64_t value, void *storage) {
    _Static_assert(sizeof(sigil_string) + SIGIL_INTEGER_BYTES <= SIGIL_INTEGER_PIECE_WORDS * sizeof(uint64_t),
                   "an integer piece must fit in the storage that generated code reserves");
    sigil_string *piece = storage;
    uint8_t *end = (uint8_t *)(piece + 1) + SIGIL_INTEGER_BYTES;
    uint8_t *start = integer_digits(value, end);
    uint64_t length = (uint64_t)(end - start);
    *piece = (sigil_string){start, length, length, 0, SIGIL_BYTES_STATIC};
    return piece;
}

uint8_t sigil_string_to_scalar(const sigil_string *value, uint32_t *scalar) {
    if (value == NULL || value->scalar_length != 1 || scalar == NULL) return 0;
    return sigil_string_scalar_at(value, 0, scalar);
}

/* The count of a literal stays zero. */
void sigil_string_retain(sigil_string *value) {
    if (value != NULL && value->refcount != 0) value->refcount++;
}

void sigil_string_release(sigil_string *value) {
    if (value == NULL || value->refcount == 0 || --value->refcount != 0) return;
    if (value->storage == SIGIL_BYTES_APART) free(value->bytes);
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

uint64_t sigil_string_previous_scalar(const sigil_string *value, uint64_t byte_offset, uint32_t *scalar) {
    do --byte_offset;
    while (byte_offset != 0 && (value->bytes[byte_offset] & 0xC0) == 0x80);
    sigil_string_next_scalar(value, byte_offset, scalar);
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
    const uint8_t *bytes = text->bytes;
    const uint8_t *target = needle->bytes;
    if (size == 1) return memchr(bytes, target[0], (size_t)length) != NULL;
    if (memcmp(bytes, target, (size_t)size) == 0) return 1;

    /* Skip runs of the initial byte. For 'aaxaa' filter on 'x' so even a
       long run of 'a' takes just one search. Scan only possible alignments. */
    uint64_t offset = 1;
    while (offset < size - 1 && target[offset] == target[0]) ++offset;
    const uint8_t *hit = memchr(bytes + offset + 1, target[offset], (size_t)(length - size));
    if (hit == NULL) return 0;

    /* Adjacent candidates need only a byte check, not another memchr. */
    for (uint64_t index = (uint64_t)(hit - bytes) - offset; index <= length - size; ++index) {
        if (bytes[index] == target[0] && bytes[index + offset] == target[offset] &&
            memcmp(bytes + index, target, (size_t)size) == 0) return 1;
    }
    return 0;
}

uint64_t sigil_string_hash(const sigil_string *value) {
    uint64_t hash = 1469598103934665603ULL;
    if (value == NULL) return 0;
    if (sigil_hash_secret_on) return sigil_hash_bytes(value->bytes, (size_t)value->byte_length);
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
    sigil_string *result = sigil_string_unwritten(bytes, scalars);
    uint8_t *joined = result->bytes;
    uint64_t offset = 0;
    for (uint64_t index = 0; index < count; index++) {
        if (values[index]->byte_length != 0) {
            memcpy(joined + offset, values[index]->bytes, (size_t)values[index]->byte_length);
        }
        offset += values[index]->byte_length;
    }
    return result;
}

/* UTF-8 text never matches inside a scalar value, so byte positions found here are scalar boundaries. */
static const uint8_t *find_bytes(const uint8_t *bytes, uint64_t length, const sigil_string *text) {
    if (text->byte_length == 0) return bytes;
    size_t width = (size_t)text->byte_length;
    while (length >= width) {
        const uint8_t *start = memchr(bytes, text->bytes[0], (size_t)(length - text->byte_length + 1));
        if (start == NULL) return NULL;
        if (start[width - 1] == text->bytes[width - 1] && memcmp(start, text->bytes, width) == 0) return start;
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

int64_t sigil_string_find_last(const sigil_string *value, const sigil_string *text) {
    uint64_t size = text->byte_length;
    if (size == 0) return (int64_t)value->scalar_length;
    if (size > value->byte_length) return -1;
    for (uint64_t start = value->byte_length - size + 1; start-- > 0;) {
        if (value->bytes[start] == text->bytes[0] && value->bytes[start + size - 1] == text->bytes[size - 1] &&
            memcmp(value->bytes + start, text->bytes, (size_t)size) == 0) {
            return (int64_t)(value->byte_length == value->scalar_length ? start : count_scalars(value->bytes, start));
        }
    }
    return -1;
}

int64_t sigil_string_find(const sigil_string *value, const sigil_string *text) {
    if (text->byte_length == 0) return 0;
    const uint8_t *start = find_bytes(value->bytes, value->byte_length, text);
    if (start == NULL) return -1;
    uint64_t at = (uint64_t)(start - value->bytes);
    /* A text of one byte per scalar needs no count: the byte offset is the scalar one. */
    return (int64_t)(value->byte_length == value->scalar_length ? at : count_scalars(value->bytes, at));
}

static const uint8_t *split_find(const uint8_t *bytes, uint64_t length, const sigil_string *separator) {
    if (separator->byte_length == 1) return memchr(bytes, separator->bytes[0], (size_t)length);
    return find_bytes(bytes, length, separator);
}

sigil_list *sigil_string_split(const sigil_string *value, const sigil_string *separator, const sigil_type_ops *ops) {
    if (separator->byte_length == 0) return NULL;
    const uint8_t *bytes = value->bytes;
    uint64_t length = value->byte_length;
    /* Count the parts first: one reservation, so the list never grows while the parts are put in. */
    uint64_t count = 1;
    for (const uint8_t *scan = bytes, *limit = bytes + length; scan < limit;) {
        const uint8_t *hit = split_find(scan, (uint64_t)(limit - scan), separator);
        if (hit == NULL) break;
        ++count;
        scan = hit + separator->byte_length;
    }
    sigil_list *parts = sigil_list_new(ops, NULL, 0);
    if (parts == NULL) sigil_abort_oom();
    if (!sigil_list_reserve(parts, count)) sigil_abort_oom();
    const uint8_t *next;
    do {
        next = split_find(bytes, length, separator);
        uint64_t size = next == NULL ? length : (uint64_t)(next - bytes);
        sigil_string *part = sigil_string_measured(bytes, size);
        if (!sigil_list_append_move(parts, &part)) sigil_abort_oom();
        if (next != NULL) {
            bytes = next + separator->byte_length;
            length -= size + separator->byte_length;
        }
    } while (next != NULL);
    return parts;
}

/* Writes the two parts to `parts` when the separator is in the text. */
uint8_t sigil_string_split_once(const sigil_string *value, const sigil_string *separator, sigil_string *parts[2]) {
    if (separator->byte_length == 0) return SIGIL_MEMBER_FAILED;
    const uint8_t *found = find_bytes(value->bytes, value->byte_length, separator);
    if (found == NULL) return SIGIL_MEMBER_UNCHANGED;
    const uint8_t *rest = found + separator->byte_length;
    parts[0] = sigil_string_measured(value->bytes, (uint64_t)(found - value->bytes));
    parts[1] = sigil_string_measured(rest, (uint64_t)(value->bytes + value->byte_length - rest));
    return SIGIL_MEMBER_CHANGED;
}

/* The lines without their `\n` or `\r\n`. The end of the last line does not begin another one. */
sigil_list *sigil_string_lines(const sigil_string *value, const sigil_type_ops *ops) {
    sigil_list *lines = sigil_list_new(ops, NULL, 0);
    if (lines == NULL) sigil_abort_oom();
    const uint8_t *start = value->bytes;
    uint64_t rest = value->byte_length;
    if (rest != 0) {
        uint64_t count = 1;
        for (const uint8_t *scan = start, *limit = start + rest; scan < limit;) {
            const uint8_t *hit = memchr(scan, '\n', (size_t)(limit - scan));
            if (hit == NULL) break;
            ++count;
            scan = hit + 1;
        }
        if (!sigil_list_reserve(lines, count)) sigil_abort_oom();
    }
    while (rest != 0) {
        const uint8_t *end = memchr(start, '\n', (size_t)rest);
        uint64_t size = end == NULL ? rest : (uint64_t)(end - start);
        uint64_t taken = end == NULL ? rest : size + 1;
        if (end != NULL && size != 0 && start[size - 1] == '\r') --size;
        sigil_string *line = sigil_string_measured(start, size);
        if (!sigil_list_append_move(lines, &line)) sigil_abort_oom();
        start += taken;
        rest -= taken;
    }
    return lines;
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
    if (count == 0) {
        sigil_string_retain((sigil_string *)value);
        return (sigil_string *)value;
    }
    uint64_t kept = value->byte_length - count * old->byte_length;
    if (replacement->byte_length != 0 && count > (SIZE_MAX - kept) / replacement->byte_length) sigil_abort_oom();
    uint64_t total = kept + count * replacement->byte_length;
    uint64_t scalars = value->scalar_length - count * old->scalar_length + count * replacement->scalar_length;
    sigil_string *result = sigil_string_unwritten(total, scalars);
    uint8_t *target = result->bytes;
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
    return result;
}

static sigil_string *trimmed(sigil_string *value, int from_start, int from_end) {
    uint64_t start = 0;
    uint64_t end = value->byte_length;
    uint32_t scalar;
    uint64_t removed = 0;
    while (from_start && start < end) {
        if (value->bytes[start] == ' ') {
            ++start;
        } else {
            uint64_t next = sigil_string_next_scalar(value, start, &scalar);
            if (!sigil_char_is_space(scalar)) break;
            start = next;
        }
        ++removed;
    }
    while (from_end && end > start) {
        if (value->bytes[end - 1] == ' ') {
            --end;
        } else {
            uint64_t previous = sigil_string_previous_scalar(value, end, &scalar);
            if (!sigil_char_is_space(scalar)) break;
            end = previous;
        }
        ++removed;
    }
    if (removed == 0) {
        sigil_string_retain(value);
        return value;
    }
    return sigil_string_new(value->bytes + start, end - start, value->scalar_length - removed);
}

sigil_string *sigil_string_trim(sigil_string *value) { return trimmed(value, 1, 1); }

sigil_string *sigil_string_trim_start(sigil_string *value) { return trimmed(value, 1, 0); }

sigil_string *sigil_string_trim_end(sigil_string *value) { return trimmed(value, 0, 1); }

sigil_string *sigil_string_join(const sigil_string *separator, const sigil_list *parts) {
    uint64_t length = sigil_list_len(parts);
    if (length == 0) return sigil_string_new(NULL, 0, 0);
    if (separator == NULL) return NULL;
    uint64_t bytes = 0, scalars = 0;
    for (uint64_t i = 0; i < length; ++i) {
        const sigil_string *part = *(sigil_string *const *)sigil_list_at(parts, i);
        if (part == NULL || part->byte_length > UINT64_MAX - bytes || part->scalar_length > UINT64_MAX - scalars)
            return NULL;
        bytes += part->byte_length;
        scalars += part->scalar_length;
    }
    uint64_t gaps = length - 1;
    if (gaps != 0 && (separator->byte_length > (UINT64_MAX - bytes) / gaps ||
                      separator->scalar_length > (UINT64_MAX - scalars) / gaps)) return NULL;
    sigil_string *result = sigil_string_unwritten(bytes + gaps * separator->byte_length,
                                                 scalars + gaps * separator->scalar_length);
    uint8_t *out = result->bytes;
    for (uint64_t i = 0; i < length; ++i) {
        if (i != 0) {
            memcpy(out, separator->bytes, (size_t)separator->byte_length);
            out += separator->byte_length;
        }
        const sigil_string *part = *(sigil_string *const *)sigil_list_at(parts, i);
        memcpy(out, part->bytes, (size_t)part->byte_length);
        out += part->byte_length;
    }
    return result;
}
