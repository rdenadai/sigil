#include "runtime_internal.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

void sigil_print_i32(int32_t value) {
    printf("%" PRId32 "\n", value);
}

void sigil_print_char(uint32_t value) {
    if (value <= 0x7F) {
        printf("%c\n", (char)value);
    } else if (value <= 0x7FF) {
        printf("%c%c\n", (char)(0xC0 | (value >> 6)), (char)(0x80 | (value & 0x3F)));
    } else if (value <= 0xFFFF) {
        printf("%c%c%c\n", (char)(0xE0 | (value >> 12)), (char)(0x80 | ((value >> 6) & 0x3F)),
               (char)(0x80 | (value & 0x3F)));
    } else {
        printf("%c%c%c%c\n", (char)(0xF0 | (value >> 18)), (char)(0x80 | ((value >> 12) & 0x3F)),
               (char)(0x80 | ((value >> 6) & 0x3F)), (char)(0x80 | (value & 0x3F)));
    }
}

void sigil_print_i64(int64_t value) {
    printf("%" PRId64 "\n", value);
}

void sigil_print_f32(float value) {
    printf("%g\n", (double)value);
}

void sigil_print_f64(double value) {
    printf("%g\n", value);
}

void sigil_print_bool(int value) {
    printf("%s\n", value ? "true" : "false");
}

void sigil_print_string(const sigil_string *value) {
    if (value == NULL) {
        printf("null\n");
        return;
    }
    fwrite(sigil_string_bytes(value), 1, (size_t)sigil_string_byte_length(value), stdout);
    fputc('\n', stdout);
}

void sigil_assert_fail(const char *message) {
    fprintf(stderr, "assertion failed: %s\n", message == NULL ? "condition is false" : message);
    fflush(stderr);
    abort();
}

void sigil_pipeline_error_report(void *error) {
    sigil_pipeline_error_value *pipeline_error = error;
    fprintf(
        stderr,
        "pipeline error [%s]: %s\n",
        pipeline_error == NULL || pipeline_error->code == NULL ? "unknown" : pipeline_error->code,
        pipeline_error == NULL || pipeline_error->message == NULL ? "unknown pipeline error" : pipeline_error->message
    );
    fflush(stderr);
}

void sigil_print_complex(double real, double imag) {
    if (imag < 0.0) {
        printf("%g%gi\n", real, imag);
    } else {
        printf("%g+%gi\n", real, imag);
    }
}
