#include "runtime_internal.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

void sigil_print_i32(int32_t value) {
    printf("%" PRId32 "\n", value);
}

void sigil_print_i32_values(const void *values, uint64_t length) {
    const int32_t *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        printf("%" PRId32, items[index]);
    }
    puts("]");
}

void sigil_print_byte_values(const void *values, uint64_t length) {
    const uint8_t *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        printf("%" PRIu8, items[index]);
    }
    puts("]");
}

void sigil_print_char_values(const void *values, uint64_t length) {
    const uint32_t *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        uint32_t value = items[index];
        if (value == '\n') printf("'\\n'");
        else if (value == '\r') printf("'\\r'");
        else if (value == '\t') printf("'\\t'");
        else if (value == '\\') printf("'\\\\'");
        else if (value == '\'') printf("'\\''");
        else if (value >= 0x20 && value <= 0x7E) printf("'%c'", (char)value);
        else printf("U+%04" PRIX32, value);
    }
    puts("]");
}

void sigil_print_string_values(const void *values, uint64_t length) {
    sigil_string *const *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        sigil_print_string_value(items[index]);
    }
    puts("]");
}

void sigil_print_string_value(const sigil_string *value) {
    if (value == NULL) {
        fputs("null", stdout);
        return;
    }
    fwrite(sigil_string_bytes(value), 1, (size_t)sigil_string_byte_length(value), stdout);
}

void sigil_print_i64_values(const void *values, uint64_t length) {
    const int64_t *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        printf("%" PRId64, items[index]);
    }
    puts("]");
}

void sigil_print_f64_values(const void *values, uint64_t length) {
    const double *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        printf("%g", items[index]);
    }
    puts("]");
}

void sigil_print_f32_values(const void *values, uint64_t length) {
    const float *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        printf("%g", (double)items[index]);
    }
    puts("]");
}

void sigil_print_bool_values(const void *values, uint64_t length) {
    const uint8_t *items = values;
    putchar('[');
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) printf(", ");
        printf("%s", items[index] ? "true" : "false");
    }
    puts("]");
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
