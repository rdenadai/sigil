#include "runtime_internal.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *read_line_dynamic(void) {
    char stack_buffer[4096];
    if (fgets(stack_buffer, sizeof(stack_buffer), stdin) == NULL) {
        return NULL;
    }
    size_t length = strlen(stack_buffer);
    while (length > 0 && (stack_buffer[length - 1] == '\n' || stack_buffer[length - 1] == '\r')) {
        stack_buffer[--length] = '\0';
    }
    char *heap = malloc(length + 1);
    if (heap == NULL) {
        sigil_abort_oom();
    }
    memcpy(heap, stack_buffer, length + 1);
    return heap;
}

char *sigil_input_line(void) {
    char *line = read_line_dynamic();
    if (line == NULL) {
        line = malloc(1);
        if (line == NULL) {
            sigil_abort_oom();
        }
        line[0] = '\0';
    }
    return line;
}
