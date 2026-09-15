#include "runtime_internal.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

void sigil_print_i32(int32_t value) {
    printf("%" PRId32 "\n", value);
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

void sigil_print_string(const char *value) {
    if (value == NULL) {
        printf("null\n");
        return;
    }
    printf("%s\n", value);
}

void sigil_assert_fail(const char *message) {
    fprintf(stderr, "assertion failed: %s\n", message == NULL ? "condition is false" : message);
    fflush(stderr);
    abort();
}

void sigil_print_complex(double real, double imag) {
    if (imag < 0.0) {
        printf("%g%gi\n", real, imag);
    } else {
        printf("%g+%gi\n", real, imag);
    }
}
