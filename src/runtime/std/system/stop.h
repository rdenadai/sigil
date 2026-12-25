#ifndef SIGIL_STOP_H
#define SIGIL_STOP_H

#include <stdint.h>

/* process.finish_within, for the wait at the end of a thread: its event loop is closed by then. */

/* The nanoseconds until the limit of this thread, or UINT64_MAX when it has none or has passed it already. */
uint64_t sigil_stop_time_left(void);
/* The time is over. Say what was cancelled, and let the program end with status 1. */
void sigil_stop_time_over(uint64_t tasks, uint64_t workers);

#endif
