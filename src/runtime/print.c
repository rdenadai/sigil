#define _DEFAULT_SOURCE
#include "portability.h"
#include "containers_internal.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <io.h>
#define dup2 _dup2
#define STDOUT_FILENO 1
#define STDERR_FILENO 2
#else
#include <unistd.h>
#endif

void sigil_print_i32(int32_t value) {
    printf("%" PRId32 "\n", value);
}

void sigil_print_items(char open, char close, const void *values, uint64_t length, uint64_t size,
                       sigil_value_printer print) {
    const uint8_t *items = values;
    sigil_put_char(open);
    for (uint64_t index = 0; index < length; ++index) {
        if (index != 0) sigil_put(", ");
        print(items + index * size);
    }
    sigil_put_char(close);
}

void sigil_print_char_item(const void *item) {
    uint32_t value = *(const uint32_t *)item;
    if (value == '\n') sigil_put("'\\n'");
    else if (value == '\r') sigil_put("'\\r'");
    else if (value == '\t') sigil_put("'\\t'");
    else if (value == '\\') sigil_put("'\\\\'");
    else if (value == '\'') sigil_put("'\\''");
    else if (value >= 0x20 && value <= 0x7E) sigil_put_format("'%c'", (char)value);
    else sigil_put_format("U+%04" PRIX32, value);
}

void sigil_print_string_item(const void *item) {
    sigil_print_string_value(*(sigil_string *const *)item);
}

void sigil_print_string_value(const sigil_string *value) {
    if (value == NULL) {
        sigil_put("null");
        return;
    }
    sigil_put_bytes(sigil_string_bytes(value), sigil_string_byte_length(value));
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
    char text[SIGIL_FLOAT_TEXT_SIZE];
    sigil_float_text(text, value, 1);
    puts(text);
}

void sigil_print_f64(double value) {
    char text[SIGIL_FLOAT_TEXT_SIZE];
    sigil_float_text(text, value, 0);
    puts(text);
}

void sigil_print_bool(int value) {
    printf("%s\n", value ? "true" : "false");
}

void sigil_print_string(const sigil_string *value) {
    if (value == NULL) {
        printf("null\n");
        return;
    }
    /* The line of another worker must not come between the text and its end. */
    SIGIL_LOCK_FILE(stdout);
    fwrite(sigil_string_bytes(value), 1, (size_t)sigil_string_byte_length(value), stdout);
    SIGIL_PUTC_UNLOCKED('\n', stdout);
    SIGIL_UNLOCK_FILE(stdout);
}

void (*sigil_assert_hook)(const char *message);
static _Thread_local const char *reported_assertion;

static void sigil_assert_header(const char *message) {
    sigil_report("assertion failed: %s", message == NULL ? "condition is false" : message);
}

void sigil_assert_fail(const char *message) {
    sigil_assert_header(message);
    if (sigil_assert_hook != NULL) sigil_assert_hook(message);
    sigil_stop(SIGIL_ABORT);
}

/* A report borrows stdout and gives it back: the other workers go on, and the releases of a test print. */
static SIGIL_THREAD_LOCAL int borrowed_stdout = -1;

/* Start the report of a failed assertion. The operands are printed next with the print
   lowering, which writes to stdout, so stdout goes to stderr until sigil_assert_abort ends the process. */
void sigil_assert_report(const char *message) {
    sigil_assert_header(message);
    reported_assertion = message;
    /* A second failure, in the text of an operand of the first, is a part of the same report. */
    if (borrowed_stdout < 0) {
        SIGIL_LOCK_FILE(stdout);
        fflush(stdout);
        borrowed_stdout = SIGIL_DUP(STDOUT_FILENO);
        if (borrowed_stdout < 0) {
            /* No descriptor to keep it with: the operands stay on stdout. */
            SIGIL_UNLOCK_FILE(stdout);
            return;
        }
    }
    SIGIL_DUP2(STDERR_FILENO, STDOUT_FILENO);
}

void sigil_assert_label(const char *label) {
    fflush(stdout);
    fputs(label, stderr);
    fflush(stderr);
}

/* Also called after a trap, which can happen in the text of an operand. */
void sigil_assert_return_stdout(void) {
    if (borrowed_stdout < 0) return;
    fflush(stdout);
    SIGIL_DUP2(borrowed_stdout, STDOUT_FILENO);
    SIGIL_CLOSE(borrowed_stdout);
    borrowed_stdout = -1;
    SIGIL_UNLOCK_FILE(stdout);
}

void sigil_assert_abort(void) {
    fflush(stdout);
    sigil_assert_return_stdout();
    if (sigil_assert_hook != NULL) sigil_assert_hook(reported_assertion);
    sigil_stop(SIGIL_ABORT);
}

/* A report shows at most this many characters of a value, and of an item or an excerpt. */
enum { SHOWN_VALUE = 200, SHOWN_ITEM = 40, BEFORE_DIFFERENCE = 10 };

static int starts_character(char byte) {
    return ((unsigned char)byte & 0xC0) != 0x80;
}

/* The bytes of the first `limit` characters. */
static size_t characters(const char *bytes, size_t length, size_t limit) {
    size_t used = 0;
    for (size_t count = 0; used < length && count < limit; ++count) {
        do {
            ++used;
        } while (used < length && !starts_character(bytes[used]));
    }
    return used;
}

/* A part of a line: its line breaks are escaped. */
static void put_part(const char *bytes, size_t length, size_t limit) {
    size_t used = characters(bytes, length, limit);
    for (size_t index = 0; index < used; ++index) {
        if (bytes[index] == '\n') fputs("\\n", stdout);
        else if (bytes[index] == '\r') fputs("\\r", stdout);
        else fputc(bytes[index], stdout);
    }
    if (used < length) fputs("...", stdout);
}

/* One operand of a failed assertion, on the stdout that sigil_assert_report borrowed. */
void sigil_assert_value(const sigil_string *value) {
    const char *bytes = (const char *)sigil_string_bytes(value);
    size_t length = (size_t)sigil_string_byte_length(value);
    size_t used = characters(bytes, length, SHOWN_VALUE);
    fwrite(bytes, 1, used, stdout);
    fputs(used < length ? "...\n" : "\n", stdout);
}

void sigil_assert_item(const sigil_string *value) {
    put_part((const char *)sigil_string_bytes(value), (size_t)sigil_string_byte_length(value), SHOWN_ITEM);
}

void sigil_assert_string_difference(const sigil_string *left, const sigil_string *right) {
    const char *first = (const char *)sigil_string_bytes(left), *second = (const char *)sigil_string_bytes(right);
    size_t first_length = (size_t)sigil_string_byte_length(left), second_length = (size_t)sigil_string_byte_length(right);
    size_t same = 0;
    while (same < first_length && same < second_length && first[same] == second[same]) ++same;
    if (same == first_length && same == second_length) return;
    while (same > 0 && ((same < first_length && !starts_character(first[same])) ||
                        (same < second_length && !starts_character(second[same])))) {
        --same;
    }
    uint64_t index = 0;
    for (size_t offset = 0; offset < same; ++offset) index += starts_character(first[offset]);
    size_t from = same;
    for (int count = 0; from > 0 && count < BEFORE_DIFFERENCE; ++count) {
        do {
            --from;
        } while (from > 0 && !starts_character(first[from]));
    }
    printf("  first difference at index %" PRIu64 ": left '", index);
    put_part(first + from, first_length - from, SHOWN_ITEM);
    fputs("', right '", stdout);
    put_part(second + from, second_length - from, SHOWN_ITEM);
    fputs("'\n", stdout);
}

static void write_text(const sigil_string *text) {
    fwrite(sigil_string_bytes(text), 1, (size_t)sigil_string_byte_length(text), stderr);
}

void sigil_pipeline_error_report(const sigil_string *code, const sigil_string *message) {
    fputs("pipeline error [", stderr);
    write_text(code);
    fputs("]: ", stderr);
    write_text(message);
    fputc('\n', stderr);
    fflush(stderr);
}

void sigil_error_report(const sigil_string *message) {
    fputs("error: ", stderr);
    write_text(message);
    fputc('\n', stderr);
    fflush(stderr);
}

/* The error of a std module that ended main: `io error [NotFound]: message`. `names` has those of the reasons. */
void sigil_std_error_report(const char *kind, const char *const *names, const void *reason,
                            const sigil_string *message) {
    fprintf(stderr, "%s error [%s]: ", kind, names[((const sigil_enum *)reason)->tag]);
    write_text(message);
    fputc('\n', stderr);
    fflush(stderr);
}

void sigil_print_complex(double real, double imag) {
    char text[SIGIL_COMPLEX_TEXT_SIZE];
    sigil_complex_text(text, real, imag);
    puts(text);
}
