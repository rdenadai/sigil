/* Calls the integer formatter of the runtime and nothing else: `format COUNT BITS`. The values are those of run.py.
 * Without COUNT_ALLOCATIONS it prints the CPU nanoseconds and the sum of the lengths of the texts. With it, which
 * slows each call down, it prints the allocations and a hash of the bytes of the texts instead. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#include "containers_internal.h"

#ifdef COUNT_ALLOCATIONS
int64_t allocation_calls(void);
#else
static int64_t allocation_calls(void) {
    return 0;
}
#endif
void sigil_string_release(sigil_string *value);
sigil_string *sigil_format_i32(int32_t value);
sigil_string *sigil_format_i64(int64_t value);

static int64_t cpu_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &now);
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    long count = strtol(argv[1], NULL, 10);
    int narrow = atoi(argv[2]) == 32;
    uint64_t state = 1, total = 0;
    int64_t calls = allocation_calls(), started = cpu_ns();
    for (long index = 0; index < count; ++index) {
        /* The shift makes short texts as frequent as long ones. */
        state = state * 6364136223846793005u + 1442695040888963407u;
        int64_t value = (int64_t)state >> ((state >> 1) % 63);
        sigil_string *text = narrow ? sigil_format_i32((int32_t)value) : sigil_format_i64(value);
#ifdef COUNT_ALLOCATIONS
        /* FNV-1a, with a zero byte after each text. */
        for (uint64_t byte = 0; byte <= text->byte_length; ++byte) {
            total ^= byte < text->byte_length ? text->bytes[byte] : 0;
            total *= 1099511628211u;
        }
#else
        total += text->byte_length;
#endif
        sigil_string_release(text);
    }
    int64_t taken = cpu_ns() - started;
#ifdef COUNT_ALLOCATIONS
    taken = allocation_calls() - calls;
#else
    (void)calls;
#endif
    printf("%lld %llu\n", (long long)taken, (unsigned long long)total);
    return 0;
}
