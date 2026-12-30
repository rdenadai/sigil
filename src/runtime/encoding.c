#include "containers_internal.h"

#include <stdlib.h>
#include <string.h>

/* The natives of std.formats.encoding, and at the end those of std.formats.binary. For hex and base64, the same loops
 * in Sigil read and write less than 50 MB in a second.
 *
 * A text with a wrong digit gives its position, and encoding.sl writes the message. The characters before a wrong one
 * are digits, so this position in bytes is also the one in characters. */

/* Result[list[byte], int64] */
typedef struct {
    uint8_t ok;
    sigil_list *bytes;
    int64_t position;
} decoded;

static const char HEX_DIGITS[] = "0123456789abcdef";
static const char BASE64_DIGITS[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
static const char BASE64_URL_DIGITS[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";

static uint8_t *room(uint64_t size) {
    uint8_t *bytes = malloc((size_t)size + 1);
    if (bytes == NULL) sigil_abort_oom();
    return bytes;
}

static void finish(uint8_t *bytes, uint64_t length, const sigil_type_ops *byte_ops, decoded *result) {
    if (length == 0) {
        free(bytes);
        bytes = NULL;
    }
    result->bytes = sigil_list_adopt(byte_ops, bytes, length, length);
    result->ok = 1;
}

/* The value of each digit, and -1 for the other bytes */
static void index_digits(int8_t values[256], const char *digits) {
    memset(values, -1, 256);
    for (int8_t value = 0; digits[value] != '\0'; value++) values[(uint8_t)digits[value]] = value;
}

sigil_string *sigil_encoding_hex(const sigil_list *data) {
    const uint8_t *bytes = data->data;
    if (data->length > UINT64_MAX / 2) sigil_abort_oom();
    sigil_string *result = sigil_string_unwritten(data->length * 2, data->length * 2);
    uint8_t *text = result->bytes;
    for (uint64_t at = 0; at < data->length; at++) {
        text[2 * at] = (uint8_t)HEX_DIGITS[bytes[at] >> 4];
        text[2 * at + 1] = (uint8_t)HEX_DIGITS[bytes[at] & 15];
    }
    return result;
}

void sigil_encoding_from_hex(const sigil_string *text, const sigil_type_ops *byte_ops, decoded *result) {
    int8_t values[256];
    index_digits(values, HEX_DIGITS);
    for (int letter = 'a'; letter <= 'f'; letter++) values[letter - 'a' + 'A'] = values[letter];
    *result = (decoded){0};
    uint8_t *bytes = room(text->byte_length / 2);
    for (uint64_t at = 0; at < text->byte_length; at++) {
        int8_t value = values[text->bytes[at]];
        if (value < 0) {
            result->position = (int64_t)at;
            free(bytes);
            return;
        }
        bytes[at / 2] = (uint8_t)(at % 2 == 0 ? value << 4 : bytes[at / 2] | value);
    }
    if (text->byte_length % 2 != 0) {
        result->position = (int64_t)text->byte_length;
        free(bytes);
        return;
    }
    finish(bytes, text->byte_length / 2, byte_ops, result);
}

/* `url` chooses the alphabet with `-` and `_`, and leaves out the `=` at the end. */
sigil_string *sigil_encoding_base64(const sigil_list *data, uint8_t url) {
    const char *digits = url ? BASE64_URL_DIGITS : BASE64_DIGITS;
    const uint8_t *bytes = data->data;
    uint64_t groups = data->length / 3, tail = data->length % 3;
    if (groups > (UINT64_MAX - 4) / 4) sigil_abort_oom();
    uint64_t size = groups * 4 + (tail == 0 ? 0 : url ? tail + 1 : 4);
    sigil_string *result = sigil_string_unwritten(size, size);
    uint8_t *text = result->bytes;
    uint64_t length = 0;
    uint64_t at = 0;
    for (; data->length - at >= 3; at += 3) {
        uint32_t group = (uint32_t)bytes[at] << 16 | (uint32_t)bytes[at + 1] << 8 | bytes[at + 2];
        text[length++] = (uint8_t)digits[group >> 18];
        text[length++] = (uint8_t)digits[group >> 12 & 63];
        text[length++] = (uint8_t)digits[group >> 6 & 63];
        text[length++] = (uint8_t)digits[group & 63];
    }
    uint64_t rest = data->length - at;
    if (rest > 0) {
        uint32_t group = (uint32_t)bytes[at] << 16 | (rest == 2 ? (uint32_t)bytes[at + 1] << 8 : 0);
        text[length++] = (uint8_t)digits[group >> 18];
        text[length++] = (uint8_t)digits[group >> 12 & 63];
        if (rest == 2) text[length++] = (uint8_t)digits[group >> 6 & 63];
        while (!url && length % 4 != 0) text[length++] = '=';
    }
    return result;
}

/* `url` chooses the alphabet with `-` and `_`, and accepts a text without the `=` at the end. */
void sigil_encoding_from_base64(const sigil_string *text, uint8_t url, const sigil_type_ops *byte_ops,
                                decoded *result) {
    int8_t values[256];
    index_digits(values, url ? BASE64_URL_DIGITS : BASE64_DIGITS);
    *result = (decoded){0};
    uint8_t *bytes = room(text->byte_length / 4 * 3 + 3);
    uint64_t length = 0;
    uint64_t at = 0;
    uint32_t group = 0; /* the bits read; only the lowest `bits` of them are not in `bytes` yet */
    int bits = 0;
    for (; at < text->byte_length; at++) {
        int8_t value = values[text->bytes[at]];
        if (value < 0) break;
        group = group << 6 | (uint32_t)value;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            bytes[length++] = (uint8_t)(group >> bits);
        }
    }

    uint64_t digits = at;
    int needs_end = digits % 4 >= 2 && !(url && digits == text->byte_length);
    while (needs_end && at % 4 != 0 && at < text->byte_length && text->bytes[at] == '=') at++;
    /* A group of one digit does not hold a byte. */
    int complete = at == text->byte_length && digits % 4 != 1 && !(needs_end && at % 4 != 0);
    if (!complete) {
        result->position = (int64_t)at;
    } else if ((group & ((1u << bits) - 1)) != 0) {
        result->position = (int64_t)digits - 1; /* the last digit has bits that no byte holds */
    } else {
        finish(bytes, length, byte_ops, result);
        return;
    }
    free(bytes);
}

/* Result[string, int64], where the position is the first byte of what is not UTF-8 */
typedef struct {
    uint8_t ok;
    sigil_string *text;
    int64_t position;
} decoded_text;

void sigil_encoding_from_utf8(const sigil_list *data, decoded_text *result) {
    uint64_t bad_offset = 0;
    *result = (decoded_text){0};
    result->text = sigil_string_from_utf8(data->data, data->length, &bad_offset);
    result->ok = result->text != NULL;
    result->position = (int64_t)bad_offset;
}

/* std.formats.binary, where `bytes` is 4 or 8 */

int64_t sigil_encoding_float_bits(double value, int64_t bytes) {
    if (bytes == 8) {
        int64_t bits;
        memcpy(&bits, &value, sizeof(bits));
        return bits;
    }
    float narrow = (float)value;
    uint32_t bits;
    memcpy(&bits, &narrow, sizeof(bits));
    return bits;
}

double sigil_encoding_float_of(int64_t bits, int64_t bytes) {
    if (bytes == 8) {
        double value;
        memcpy(&value, &bits, sizeof(value));
        return value;
    }
    uint32_t low = (uint32_t)bits;
    float narrow;
    memcpy(&narrow, &low, sizeof(narrow));
    return narrow;
}

sigil_list *sigil_encoding_part(const sigil_list *bytes, int64_t start, int64_t count, const sigil_type_ops *byte_ops) {
    /* An empty list can have no storage. */
    sigil_list *part = sigil_list_new(byte_ops, count > 0 ? (const uint8_t *)bytes->data + start : NULL, (uint64_t)count);
    if (part == NULL) sigil_abort_oom();
    return part;
}

/* Add the bytes from `start` up to `end` to another list. */
void sigil_encoding_append_bytes(sigil_list *target, const sigil_list *source, int64_t start, int64_t end) {
    if (start < 0 || end > (int64_t)source->length || start >= end) return;
    if (target == source) {
        /* Its bytes move when it grows. */
        sigil_list *copy = sigil_encoding_part(source, start, end - start, &source->ops);
        if (!sigil_list_extend(target, copy)) sigil_abort_oom();
        sigil_list_release(copy);
        return;
    }
    sigil_list part = *source;
    part.data = (uint8_t *)source->data + start;
    part.length = (uint64_t)(end - start);
    if (!sigil_list_extend(target, &part)) sigil_abort_oom();
}
