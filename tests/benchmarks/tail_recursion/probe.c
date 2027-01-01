/* Link separately so both builds use the same fixed stack probe. */
#include <inttypes.h>
#include <stdio.h>
#include <time.h>

int64_t allocation_calls(void);
static uintptr_t first, maximum;
static int64_t start, allocations, samples;

static int64_t now(void) {
    struct timespec stamp;
    clock_gettime(CLOCK_MONOTONIC, &stamp);
    return (int64_t)stamp.tv_sec * 1000000000 + stamp.tv_nsec;
}

__attribute__((noinline)) void sample_stack(void) {
    volatile char marker;
    uintptr_t here = (uintptr_t)&marker;
    if (samples++ == 0) first = here;
    uintptr_t delta = here > first ? here - first : first - here;
    if (delta > maximum) maximum = delta;
}

void start_walk(void) {
    allocations = allocation_calls();
    start = now();
}

void finish_walk(void) {
    int64_t elapsed = now() - start;
    fprintf(stderr, "%" PRId64 " %" PRId64 " %" PRId64 " %" PRIuPTR "\n",
            elapsed, allocation_calls() - allocations, samples, maximum);
}
