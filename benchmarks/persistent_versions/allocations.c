/* Count what the program allocates: the linker sends its calls here with `--wrap`. */
#include <malloc.h>
#include <stdint.h>
#include <stdlib.h>

void *__real_malloc(size_t size);
void *__real_calloc(size_t count, size_t size);
void *__real_realloc(void *block, size_t size);
void __real_free(void *block);

static int64_t calls, bytes;

static void *counted(void *block) {
    calls++;
    bytes += (int64_t)malloc_usable_size(block);
    return block;
}

void *__wrap_malloc(size_t size) { return counted(__real_malloc(size)); }
void *__wrap_calloc(size_t count, size_t size) { return counted(__real_calloc(count, size)); }

void *__wrap_realloc(void *block, size_t size) {
    bytes -= (int64_t)malloc_usable_size(block);
    return counted(__real_realloc(block, size));
}

void __wrap_free(void *block) {
    bytes -= (int64_t)malloc_usable_size(block);
    __real_free(block);
}

int64_t allocation_calls(void) { return calls; }
int64_t allocated_bytes(void) { return bytes; }
