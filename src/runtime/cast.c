#define _GNU_SOURCE
#include "runtime_internal.h"

#include <errno.h>
#include <float.h>
#include <inttypes.h>
#include <locale.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <strings.h>
#include <string.h>
#ifdef __APPLE__
#include <xlocale.h>
#endif

static int at_numeric_end(const char *end) {
    return *end == '\0' || (*end == '\n' && end[1] == '\0');
}

static int parse_int32(const char *text, int32_t *out) {
    if (text == NULL || *text == '\0') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    long long value = strtoll(text, &end, 10);
    if (errno != 0 || end == text || !at_numeric_end(end)) {
        return 0;
    }
    if (value < INT32_MIN || value > INT32_MAX) {
        return 0;
    }
    *out = (int32_t)value;
    return 1;
}

static int parse_int64(const char *text, int64_t *out) {
    if (text == NULL || *text == '\0') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    long long value = strtoll(text, &end, 10);
    if (errno != 0 || end == text || !at_numeric_end(end)) {
        return 0;
    }
    *out = (int64_t)value;
    return 1;
}

/* A float32 is read with strtof: rounding to float64 first could give a neighbor of the nearest float32. */
static int parse_float(const char *text, int is_float32, double *out) {
    /* C code linked into the program can set a locale with another decimal point. */
    static locale_t c_locale;
    if (c_locale == (locale_t)0) c_locale = newlocale(LC_ALL_MASK, "C", (locale_t)0);
    if (c_locale == (locale_t)0) sigil_abort_oom();
    if (text == NULL || *text == '\0') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    double value = is_float32 ? (double)strtof_l(text, &end, c_locale) : strtod_l(text, &end, c_locale);
    if (end == text || !at_numeric_end(end)) {
        return 0;
    }
    /* ERANGE also reports a subnormal, which is a value. Only infinity and zero lost the number. */
    if (errno != 0 && (value == 0.0 || isinf(value))) {
        return 0;
    }
    *out = value;
    return 1;
}

static int parse_bool(const char *text, int *out) {
    if (text == NULL) {
        return 0;
    }
    while (*text == ' ' || *text == '\t') {
        text++;
    }
    if (strcasecmp(text, "true") == 0 || strcmp(text, "1") == 0) {
        *out = 1;
        return 1;
    }
    if (strcasecmp(text, "false") == 0 || strcmp(text, "0") == 0 || *text == '\0') {
        *out = 0;
        return 1;
    }
    return 0;
}

static int has_embedded_nul(const sigil_string *input) {
    return input != NULL && memchr(sigil_string_bytes(input), 0, (size_t)sigil_string_byte_length(input)) != NULL;
}

static void reject_embedded_nul(const sigil_string *input, const char *target) {
    if (has_embedded_nul(input)) {
        fprintf(stderr, "cannot parse string containing NUL as %s\n", target);
        fflush(stderr);
        abort();
    }
}

static int reads_back(const char *text, double value, int is_float32) {
    return is_float32 ? strtof(text, NULL) == (float)value : strtod(text, NULL) == value;
}

/* A normal power of two: the next value down is half as far as the next value up. */
static int is_power_of_two(double value, int is_float32) {
    if (is_float32) {
        float narrow = (float)value;
        uint32_t bits;
        memcpy(&bits, &narrow, sizeof bits);
        return (bits & 0x7FFFFFu) == 0 && (bits & 0x7F800000u) != 0;
    }
    uint64_t bits;
    memcpy(&bits, &value, sizeof bits);
    return (bits & 0xFFFFFFFFFFFFFull) == 0 && (bits & 0x7FF0000000000000ull) != 0;
}

/* Turn a %e text into the next decimal up in magnitude with as many digits: 1.29e+05 into 1.30e+05, 9.99e+05 into
   1.00e+06. The decimal point stays as printf wrote it, so strtod still reads the text in any locale. */
static void next_decimal_up(char *text) {
    char *mark = strrchr(text, 'e');
    for (ptrdiff_t index = mark - text - 1; index >= 0; --index) {
        if (text[index] < '0' || text[index] > '9') continue;
        if (text[index] != '9') {
            ++text[index];
            return;
        }
        text[index] = '0';
    }
    text[text[0] == '-'] = '1';
    long long exponent = strtoll(mark + 1, NULL, 10);
    snprintf(mark + 1, SIGIL_FLOAT_TEXT_SIZE - (size_t)(mark + 1 - text), "%+03lld", exponent + 1);
}

/* Write a %e text with `digits` significant digits that reads back to the value, and report whether there is one.
   The nearest such decimal is the one to try, except at a power of two: there the values that read back reach twice
   as far up as down, so the next decimal up can read back when the nearest one, below the value, does not. */
static int round_trip_text(char *text, double value, int is_float32, int digits) {
    snprintf(text, SIGIL_FLOAT_TEXT_SIZE, "%.*e", digits - 1, value);
    if (reads_back(text, value, is_float32)) return 1;
    if (!is_power_of_two(value, is_float32)) return 0;
    next_decimal_up(text);
    return reads_back(text, value, is_float32);
}

/* Lay out the digits of a %e text as %g does with a precision of at least 6, always with a '.' point. */
static int float_layout(char *out, const char *text) {
    const char *mark = strrchr(text, 'e');
    int exponent = (int)strtoll(mark + 1, NULL, 10);
    char digits[SIGIL_FLOAT_TEXT_SIZE];
    int count = 0;
    for (const char *at = text; at < mark; ++at) {
        if (*at >= '0' && *at <= '9') digits[count++] = *at;
    }
    while (count > 1 && digits[count - 1] == '0') --count;
    char *end = out;
    if (text[0] == '-') *end++ = '-';
    if (exponent < -4 || exponent >= (count > 6 ? count : 6)) {
        *end++ = digits[0];
        if (count > 1) *end++ = '.';
        memcpy(end, digits + 1, (size_t)count - 1);
        end += count - 1;
        end += snprintf(end, SIGIL_FLOAT_TEXT_SIZE - (size_t)(end - out), "e%+03d", exponent);
    } else if (exponent < 0) {
        *end++ = '0';
        *end++ = '.';
        for (int zeros = -1 - exponent; zeros > 0; --zeros) *end++ = '0';
        memcpy(end, digits, (size_t)count);
        end += count;
    } else {
        for (int index = 0; index < count || index <= exponent; ++index) {
            if (index == exponent + 1) *end++ = '.';
            *end++ = index < count ? digits[index] : '0';
        }
    }
    *end = '\0';
    return (int)(end - out);
}

/* The text of a float: the shortest decimal that reads back to the same value (Python's repr rule), checked with
   strtof for a float32 so it is not judged as a float64. The digits are laid out as %g lays them out with a
   precision of at least 6, so whole numbers keep their spelling ("1", "100000", "1e+06"). */
int sigil_float_text(char *out, double value, int is_float32) {
    if (!isfinite(value)) {
        return snprintf(out, SIGIL_FLOAT_TEXT_SIZE, "%g", value);
    }
    /* With more digits a text only reads back more often, so search the digit count: a value written with few
       digits reads back with 15 (6 for a float32), a computed one usually needs 16 or 17 (7 to 9). */
    int max_digits = is_float32 ? 9 : 17;
    int digits = is_float32 ? FLT_DIG : DBL_DIG;
    char text[SIGIL_FLOAT_TEXT_SIZE];
    char best[SIGIL_FLOAT_TEXT_SIZE];
    if (round_trip_text(best, value, is_float32, digits)) {
        int low = 1;
        while (low < digits) {
            int middle = (low + digits) / 2;
            if (round_trip_text(text, value, is_float32, middle)) {
                digits = middle;
                memcpy(best, text, sizeof best);
            } else {
                low = middle + 1;
            }
        }
    } else {
        while (!round_trip_text(best, value, is_float32, ++digits) && digits < max_digits) {
        }
    }
    return float_layout(out, best);
}

/* "1+2i", "1-2i": the real and imaginary parts as float64 texts. */
int sigil_complex_text(char *out, double real, double imag) {
    int length = sigil_float_text(out, real, 0);
    if (!(imag < 0.0)) out[length++] = '+';
    length += sigil_float_text(out + length, imag, 0);
    out[length++] = 'i';
    out[length] = '\0';
    return length;
}

static char *format_value(int kind, void *value) {
    char stack[64];
    int written = 0;
    switch (kind) {
        case 0:
            written = snprintf(stack, sizeof(stack), "%" PRId32, *(int32_t *)value);
            break;
        case 1:
            written = snprintf(stack, sizeof(stack), "%" PRId64, *(int64_t *)value);
            break;
        case 2:
            written = sigil_float_text(stack, *(float *)value, 1);
            break;
        case 3:
            written = sigil_float_text(stack, *(double *)value, 0);
            break;
        case 4:
            written = snprintf(stack, sizeof(stack), "%s", *(int *)value ? "true" : "false");
            break;
        default:
            stack[0] = '\0';
            written = 0;
    }
    if (written < 0) {
        stack[0] = '\0';
        written = 0;
    }
    char *heap = malloc((size_t)written + 1);
    if (heap == NULL) sigil_abort_oom();
    memcpy(heap, stack, (size_t)written + 1);
    return heap;
}

int32_t sigil_parse_i32_value(const sigil_string *input) {
    reject_embedded_nul(input, "int32");
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    int32_t value = 0;
    if (!parse_int32(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as int32\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    free(text);
    return value;
}

int64_t sigil_parse_i64_value(const sigil_string *input) {
    reject_embedded_nul(input, "int64");
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    int64_t value = 0;
    if (!parse_int64(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as int64\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    free(text);
    return value;
}

float sigil_parse_f32_value(const sigil_string *input) {
    reject_embedded_nul(input, "float32");
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    double value = 0.0;
    if (!parse_float(text, 1, &value)) {
        fprintf(stderr, "cannot parse '%s' as float32\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    free(text);
    return (float)value;
}

double sigil_parse_f64_value(const sigil_string *input) {
    reject_embedded_nul(input, "float64");
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    double value = 0.0;
    if (!parse_float(text, 0, &value)) {
        fprintf(stderr, "cannot parse '%s' as float64\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    free(text);
    return value;
}

int sigil_parse_bool_value(const sigil_string *input) {
    reject_embedded_nul(input, "bool");
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    int value = 0;
    if (!parse_bool(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as bool\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    free(text);
    return value;
}

sigil_string *sigil_format_i32(int32_t value) {
    char *text = format_value(0, &value);
    sigil_string *result = sigil_string_new((const uint8_t *)text, strlen(text), UINT64_MAX);
    free(text);
    return result;
}

sigil_string *sigil_format_i64(int64_t value) {
    char *text = format_value(1, &value);
    sigil_string *result = sigil_string_new((const uint8_t *)text, strlen(text), UINT64_MAX);
    free(text);
    return result;
}

sigil_string *sigil_format_f32(float value) {
    char *text = format_value(2, &value);
    sigil_string *result = sigil_string_new((const uint8_t *)text, strlen(text), UINT64_MAX);
    free(text);
    return result;
}

sigil_string *sigil_format_f64(double value) {
    char *text = format_value(3, &value);
    sigil_string *result = sigil_string_new((const uint8_t *)text, strlen(text), UINT64_MAX);
    free(text);
    return result;
}

sigil_string *sigil_format_complex(double real, double imag) {
    char text[SIGIL_COMPLEX_TEXT_SIZE];
    int written = sigil_complex_text(text, real, imag);
    return sigil_string_new((const uint8_t *)text, (uint64_t)written, UINT64_MAX);
}

sigil_string *sigil_format_bool(int value) {
    char *text = format_value(4, &value);
    sigil_string *result = sigil_string_new((const uint8_t *)text, strlen(text), UINT64_MAX);
    free(text);
    return result;
}
