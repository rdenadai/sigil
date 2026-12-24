/* Where the printers write: to the output of the program, or to the string that `string(value)` builds. */
#include "runtime_internal.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct sigil_text {
    struct sigil_text *outer;
    uint8_t *bytes;
    size_t length;
    size_t capacity;
} sigil_text;

static _Thread_local sigil_text *current;

void sigil_put_bytes(const void *bytes, uint64_t length) {
    if (length == 0) return;
    if (current == NULL) {
        fwrite(bytes, 1, (size_t)length, stdout);
        return;
    }
    if (length > SIZE_MAX / 2 - current->length) sigil_abort_oom();
    size_t needed = current->length + (size_t)length;
    if (needed > current->capacity) {
        size_t capacity = needed < 32 ? 64 : needed * 2;
        uint8_t *grown = realloc(current->bytes, capacity);
        if (grown == NULL) sigil_abort_oom();
        current->bytes = grown;
        current->capacity = capacity;
    }
    memcpy(current->bytes + current->length, bytes, (size_t)length);
    current->length = needed;
}

void sigil_put(const char *text) {
    sigil_put_bytes(text, strlen(text));
}

void sigil_put_char(char character) {
    sigil_put_bytes(&character, 1);
}

void sigil_put_format(const char *format, ...) {
    char text[64];
    va_list arguments;
    va_start(arguments, format);
    vsnprintf(text, sizeof(text), format, arguments);
    va_end(arguments);
    sigil_put(text);
}

/* The printers called until sigil_text_end write to a new string. */
void sigil_text_begin(void) {
    sigil_text *text = calloc(1, sizeof(*text));
    if (text == NULL) sigil_abort_oom();
    text->outer = current;
    current = text;
}

sigil_string *sigil_text_end(void) {
    sigil_text *text = current;
    sigil_string *result = sigil_string_new(text->bytes, text->length, UINT64_MAX);
    current = text->outer;
    free(text->bytes);
    free(text);
    return result;
}

/* A `to_string` method can print. Its output must not end up in the string that is being built. */
void *sigil_text_pause(void) {
    sigil_text *text = current;
    current = NULL;
    return text;
}

/* Continue with the string, and add to it the text that the method returned. */
void sigil_text_resume(void *paused, sigil_string *part) {
    current = paused;
    sigil_print_string_value(part);
    sigil_string_release(part);
}
