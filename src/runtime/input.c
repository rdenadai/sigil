#define _DEFAULT_SOURCE
#include "runtime_internal.h"

#include <stdio.h>
#include <stdlib.h>

static uint8_t *read_line_dynamic(uint64_t *out_length) {
    size_t capacity = 256;
    size_t length = 0;
    uint8_t *line = malloc(capacity);
    if (line == NULL) sigil_abort_oom();
    int character;
    /* One worker reads a whole line, not single characters of it. */
    SIGIL_LOCK_FILE(stdin);
    while ((character = SIGIL_GETC_UNLOCKED(stdin)) != EOF && character != '\n') {
        if (length + 1 >= capacity) {
            if (capacity > (size_t)-1 / 2) {
                sigil_abort_oom();
            }
            capacity *= 2;
            uint8_t *grown = realloc(line, capacity);
            if (grown == NULL) {
                free(line);
                sigil_abort_oom();
            }
            line = grown;
        }
            line[length++] = (uint8_t)character;
    }
    /* A reader of std.files.io on the same stream would take the old failure for its own. The end of input stays
       set. */
    int failed = character == EOF && ferror(stdin);
    if (failed) clearerr(stdin);
    SIGIL_UNLOCK_FILE(stdin);
    /* A line cut off by a failure is not a line. */
    if (failed || (character == EOF && length == 0)) {
        free(line);
        return NULL;
    }
    if (length > 0 && line[length - 1] == '\r') {
        length--;
    }
    *out_length = length;
    return line;
}

sigil_string *sigil_input_line(void) {
    uint64_t length = 0;
    uint8_t *line = read_line_dynamic(&length);
    if (line == NULL) {
        return sigil_string_new(NULL, 0, 0);
    }
    sigil_string *result = sigil_string_from_input(line, length);
    free(line);
    return result;
}

/* input(prompt): the prompt has no line ending, so it is flushed before the read waits. */
sigil_string *sigil_input_prompt(const sigil_string *prompt) {
    SIGIL_LOCK_FILE(stdout);
    fwrite(sigil_string_bytes(prompt), 1, (size_t)sigil_string_byte_length(prompt), stdout);
    fflush(stdout);
    SIGIL_UNLOCK_FILE(stdout);
    return sigil_input_line();
}
