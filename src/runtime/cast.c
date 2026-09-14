#include "runtime_internal.h"

#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <strings.h>
#include <string.h>

static int parse_int32(const char *text, int32_t *out) {
    if (text == NULL || *text == '\0') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    long long value = strtoll(text, &end, 10);
    if (errno != 0 || end == text || (*end != '\0' && *end != '\n')) {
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
    if (errno != 0 || end == text || (*end != '\0' && *end != '\n')) {
        return 0;
    }
    *out = (int64_t)value;
    return 1;
}

static int parse_double(const char *text, double *out) {
    if (text == NULL || *text == '\0') {
        return 0;
    }
    char *end = NULL;
    errno = 0;
    double value = strtod(text, &end);
    if (errno != 0 || end == text || (*end != '\0' && *end != '\n')) {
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
            written = snprintf(stack, sizeof(stack), "%g", *(float *)value);
            break;
        case 3:
            written = snprintf(stack, sizeof(stack), "%g", *(double *)value);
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
    if (heap == NULL) {
        sigil_abort_oom();
    }
    memcpy(heap, stack, (size_t)written + 1);
    return heap;
}

char *sigil_parse_i32_or_abort(const char *text) {
    int32_t value = 0;
    if (!parse_int32(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as int32\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    return format_value(0, &value);
}

char *sigil_parse_i64_or_abort(const char *text) {
    int64_t value = 0;
    if (!parse_int64(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as int64\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    return format_value(1, &value);
}

char *sigil_parse_f32_or_abort(const char *text) {
    double value = 0.0;
    if (!parse_double(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as float32\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    float f = (float)value;
    return format_value(2, &f);
}

char *sigil_parse_f64_or_abort(const char *text) {
    double value = 0.0;
    if (!parse_double(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as float64\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    return format_value(3, &value);
}

char *sigil_parse_bool_or_abort(const char *text) {
    int value = 0;
    if (!parse_bool(text, &value)) {
        fprintf(stderr, "cannot parse '%s' as bool\n", text == NULL ? "" : text);
        fflush(stderr);
        abort();
    }
    return format_value(4, &value);
}

char *sigil_format_i32(int32_t value) {
    return format_value(0, &value);
}

char *sigil_format_i64(int64_t value) {
    return format_value(1, &value);
}

char *sigil_format_f32(float value) {
    return format_value(2, &value);
}

char *sigil_format_f64(double value) {
    return format_value(3, &value);
}

char *sigil_format_bool(int value) {
    return format_value(4, &value);
}
