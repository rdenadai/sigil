/* The errno of the last failed call, where the platform keeps it, and whether that failure was a signal.
   The compiler reads them to tell an interrupted wait from a real failure. The names do not start with
   `sigil_`, because the analyzer reserves that prefix for the runtime and keeps extern declarations away
   from it. */
#include <errno.h>
#include <stdint.h>

int32_t platform_errno_value(void) {
    /* errno is a macro that names the place where the platform keeps it: __errno_location on glibc, __error on
       macOS and the BSDs, and _errno on Windows. */
    return errno;
}

int32_t platform_errno_interrupted(void) {
    return platform_errno_value() == EINTR;
}
