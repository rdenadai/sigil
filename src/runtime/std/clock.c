#include "../runtime_internal.h"

#include <time.h>

/* The clocks of std.time, in nanoseconds. An int64 holds them until the year 2262. */

static int64_t read_clock(clockid_t clock) {
    struct timespec now;
    if (clock_gettime(clock, &now) != 0) abort();
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

int64_t sigil_clock_monotonic(void) {
    return read_clock(CLOCK_MONOTONIC);
}

int64_t sigil_clock_system(void) {
    return read_clock(CLOCK_REALTIME);
}
