#include "runtime_internal.h"

#include <stdio.h>
#include <stdlib.h>

static char *read_line_dynamic(void) {
    size_t capacity = 256;
    size_t length = 0;
    char *line = sigil_string_alloc(capacity);
    int character;
    while ((character = fgetc(stdin)) != EOF && character != '\n') {
        if (length + 1 >= capacity) {
            if (capacity > (size_t)-1 / 2) {
                sigil_abort_oom();
            }
            capacity *= 2;
            line = sigil_string_realloc(line, capacity);
        }
        line[length++] = (char)character;
    }
    if (character == EOF && length == 0) {
        return NULL;
    }
    if (length > 0 && line[length - 1] == '\r') {
        length--;
    }
    line[length] = '\0';
    return line;
}

char *sigil_input_line(void) {
    char *line = read_line_dynamic();
    if (line == NULL) {
        line = sigil_string_alloc(1);
        line[0] = '\0';
    }
    return line;
}
