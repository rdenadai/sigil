#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static long comparisons, allocations, equalities, retains;

#ifdef COUNTS
extern int32_t __real_sigil_string_compare(const void *, const void *);
int32_t __wrap_sigil_string_compare(const void *a, const void *b) {
    ++comparisons;
    return __real_sigil_string_compare(a, b);
}

extern uint8_t __real_sigil_string_equals(const void *, const void *);
uint8_t __wrap_sigil_string_equals(const void *a, const void *b) {
    ++equalities;
    return __real_sigil_string_equals(a, b);
}

extern void __real_sigil_string_retain(void *);
void __wrap_sigil_string_retain(void *value) {
    ++retains;
    __real_sigil_string_retain(value);
}

#define COUNT(fn, args, call) \
    extern void *__real_##fn args; \
    void *__wrap_##fn args { ++allocations; return __real_##fn call; }
COUNT(malloc, (size_t n), (n))
COUNT(calloc, (size_t n, size_t s), (n, s))
COUNT(realloc, (void *p, size_t n), (p, n))
COUNT(aligned_alloc, (size_t a, size_t n), (a, n))
#endif

static long now(clockid_t clock) {
    struct timespec stamp;
    if (clock_gettime(clock, &stamp) != 0) abort();
    return stamp.tv_sec * 1000000000L + stamp.tv_nsec;
}

void mark_phase(int32_t phase) {
    static int previous;
    static long cpu, wall;
    if (previous) {
        long elapsed = now(CLOCK_MONOTONIC) - wall;
        long used = now(CLOCK_PROCESS_CPUTIME_ID) - cpu;
        fprintf(stderr, "%d %ld %ld %ld %ld %ld %ld\n", previous, used, elapsed, comparisons, allocations, equalities, retains);
    }
    previous = phase;
    comparisons = allocations = equalities = retains = 0;
    cpu = now(CLOCK_PROCESS_CPUTIME_ID);
    wall = now(CLOCK_MONOTONIC);
}
