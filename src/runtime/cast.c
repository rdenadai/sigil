#define _GNU_SOURCE
#include "runtime_internal.h"

#include <errno.h>
#include <inttypes.h>
#include <locale.h>
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#ifndef _MSC_VER
/* The compiler of Windows has no strings.h: its strcasecmp is _stricmp. */
#include <strings.h>
#endif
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
    static _Atomic(SIGIL_LOCALE_TYPE) shared_locale;
    SIGIL_LOCALE_TYPE c_locale = atomic_load(&shared_locale);
    if (c_locale == (SIGIL_LOCALE_TYPE)0) {
        c_locale = SIGIL_CREATE_C_LOCALE();
        if (c_locale == (SIGIL_LOCALE_TYPE)0) sigil_abort_oom();
        SIGIL_LOCALE_TYPE first = (SIGIL_LOCALE_TYPE)0;
        /* Another worker can be here too: both use the one that is stored first. */
        if (!atomic_compare_exchange_strong(&shared_locale, &first, c_locale)) {
            SIGIL_FREE_LOCALE(c_locale);
            c_locale = first;
        }
    }
    if (text == NULL || *text == '\0') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    double value = is_float32 ? (double)SIGIL_STRTOF_L(text, &end, c_locale) : SIGIL_STRTOD_L(text, &end, c_locale);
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
    if (SIGIL_CASE_EQUAL(text, "true") || strcmp(text, "1") == 0) {
        *out = 1;
        return 1;
    }
    if (SIGIL_CASE_EQUAL(text, "false") || strcmp(text, "0") == 0 || *text == '\0') {
        *out = 0;
        return 1;
    }
    return 0;
}

/* The text that print writes for a complex: the real part, then the signed imaginary part and `i`. */
static int parse_complex(const char *text, double *parts) {
    if (text == NULL) return 0;
    size_t length = strlen(text);
    if (length > 0 && text[length - 1] == '\n') length--;
    if (length < 3 || text[length - 1] != 'i') return 0;
    /* The last sign that does not belong to an exponent starts the imaginary part. */
    size_t split = length - 2;
    while (split > 0 && !((text[split] == '+' || text[split] == '-') && text[split - 1] != 'e' && text[split - 1] != 'E')) {
        split--;
    }
    if (split == 0) return 0;
    char *copy = strdup(text);
    if (copy == NULL) sigil_abort_oom();
    copy[length - 1] = '\0';
    const char *imaginary = copy + split + (text[split] == '+' ? 1 : 0);
    int valid = !(text[split] == '+' && (*imaginary == '+' || *imaginary == '-'));
    valid = valid && parse_float(imaginary, 0, &parts[1]);
    copy[split] = '\0';
    valid = valid && parse_float(copy, 0, &parts[0]);
    free(copy);
    return valid;
}

static int has_embedded_nul(const sigil_string *input) {
    return input != NULL && memchr(sigil_string_bytes(input), 0, (size_t)sigil_string_byte_length(input)) != NULL;
}

static void reject_embedded_nul(const sigil_string *input, const char *target, const char *file, sigil_place place) {
    if (has_embedded_nul(input)) {
        sigil_report_at(file, place, "cannot parse string containing NUL as %s", target);
        sigil_stop(SIGIL_ABORT);
    }
}

/* The text of a float: the shortest decimal that reads back to the same value (Python's repr rule), as a float32 or
   as a float64. The digits are laid out as %g lays them out with a precision of at least 6, always with a '.' point,
   so whole numbers keep their spelling ("1", "100000", "1e+06"). */
int sigil_float_text(char *out, double value, int is_float32) {
    if (!isfinite(value)) {
        /* The hardware decides the sign of a NaN, which has no meaning. */
        return snprintf(out, SIGIL_FLOAT_TEXT_SIZE, "%g", isnan(value) ? NAN : value);
    }
    char digits[SIGIL_FLOAT_DIGITS];
    int exponent;
    int count = sigil_float_digits(digits, value, is_float32, &exponent);
    char *end = out;
    if (signbit(value)) *end++ = '-';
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

/* "1+2i", "1-2i": the real and imaginary parts as float64 texts. */
int sigil_complex_text(char *out, double real, double imag) {
    int length = sigil_float_text(out, real, 0);
    if (isnan(imag) || !signbit(imag)) out[length++] = '+';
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

int32_t sigil_parse_i32_value(const sigil_string *input, const char *file, sigil_place place) {
    reject_embedded_nul(input, "int32", file, place);
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    int32_t value = 0;
    if (!parse_int32(text, &value)) {
        sigil_report_at(file, place, "cannot parse '%s' as int32", text == NULL ? "" : text);
        sigil_stop(SIGIL_ABORT);
    }
    free(text);
    return value;
}

int64_t sigil_parse_i64_value(const sigil_string *input, const char *file, sigil_place place) {
    reject_embedded_nul(input, "int64", file, place);
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    int64_t value = 0;
    if (!parse_int64(text, &value)) {
        sigil_report_at(file, place, "cannot parse '%s' as int64", text == NULL ? "" : text);
        sigil_stop(SIGIL_ABORT);
    }
    free(text);
    return value;
}

float sigil_parse_f32_value(const sigil_string *input, const char *file, sigil_place place) {
    reject_embedded_nul(input, "float32", file, place);
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    double value = 0.0;
    if (!parse_float(text, 1, &value)) {
        sigil_report_at(file, place, "cannot parse '%s' as float32", text == NULL ? "" : text);
        sigil_stop(SIGIL_ABORT);
    }
    free(text);
    return (float)value;
}

double sigil_parse_f64_value(const sigil_string *input, const char *file, sigil_place place) {
    reject_embedded_nul(input, "float64", file, place);
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    double value = 0.0;
    if (!parse_float(text, 0, &value)) {
        sigil_report_at(file, place, "cannot parse '%s' as float64", text == NULL ? "" : text);
        sigil_stop(SIGIL_ABORT);
    }
    free(text);
    return value;
}

void sigil_parse_complex_value(const sigil_string *input, const char *file, sigil_place place, double *parts) {
    reject_embedded_nul(input, "complex", file, place);
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    if (!parse_complex(text, parts)) {
        sigil_report_at(file, place, "cannot parse '%s' as complex", text == NULL ? "" : text);
        sigil_stop(SIGIL_ABORT);
    }
    free(text);
}

int sigil_parse_bool_value(const sigil_string *input, const char *file, sigil_place place) {
    reject_embedded_nul(input, "bool", file, place);
    char *text = input == NULL ? NULL : sigil_string_to_cstr(input);
    int value = 0;
    if (!parse_bool(text, &value)) {
        sigil_report_at(file, place, "cannot parse '%s' as bool", text == NULL ? "" : text);
        sigil_stop(SIGIL_ABORT);
    }
    free(text);
    return value;
}

static sigil_string *parse_error(const sigil_string *input, const char *target) {
    char suffix[24];
    if (has_embedded_nul(input)) {
        char message[64];
        int length = snprintf(message, sizeof(message), "cannot parse string containing NUL as %s", target);
        return sigil_string_new((const uint8_t *)message, (uint64_t)length, UINT64_MAX);
    }
    static const char prefix[] = "cannot parse '";
    size_t start = sizeof(prefix) - 1, text = (size_t)sigil_string_byte_length(input);
    size_t end = (size_t)snprintf(suffix, sizeof(suffix), "' as %s", target);
    uint8_t *message = text > SIZE_MAX - start - end ? NULL : malloc(start + text + end);
    if (message == NULL) sigil_abort_oom();
    memcpy(message, prefix, start);
    if (text != 0) memcpy(message + start, sigil_string_bytes(input), text);
    memcpy(message + start + text, suffix, end);
    sigil_string *error = sigil_string_new(message, start + text + end, UINT64_MAX);
    free(message);
    return error;
}

/* `T.parse(text)`: what the conversion of a text accepts, without stopping the program. The number of each type is
   the one that code generation gives it. */
uint8_t sigil_try_parse(const sigil_string *input, uint32_t kind, void *value, sigil_string **error) {
    static const char *const names[] = {"bool",  "byte",    "int8",    "int32", "int64",
                                        "float32", "float64", "char", "complex"};
    char *text = has_embedded_nul(input) ? NULL : sigil_string_to_cstr(input);
    int32_t narrow = 0;
    double real = 0.0;
    int valid = 0;
    switch (kind) {
        case 0:
            valid = text != NULL && (strcmp(text, "true") == 0 || strcmp(text, "false") == 0);
            *(uint8_t *)value = valid && text[0] == 't';
            break;
        case 1:
            valid = parse_int32(text, &narrow) && narrow >= 0 && narrow <= UINT8_MAX;
            *(uint8_t *)value = (uint8_t)narrow;
            break;
        case 2:
            valid = parse_int32(text, &narrow) && narrow >= INT8_MIN && narrow <= INT8_MAX;
            *(int8_t *)value = (int8_t)narrow;
            break;
        case 3:
            valid = parse_int32(text, value);
            break;
        case 4:
            valid = parse_int64(text, value);
            break;
        case 5:
            valid = parse_float(text, 1, &real);
            *(float *)value = (float)real;
            break;
        case 6:
            valid = parse_float(text, 0, value);
            break;
        case 8:
            valid = parse_complex(text, value);
            break;
        default:
            valid = sigil_string_to_scalar(input, value);
    }
    free(text);
    *error = valid ? NULL : parse_error(input, names[kind]);
    return (uint8_t)valid;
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
