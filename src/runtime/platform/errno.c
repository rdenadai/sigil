/* The errno of the last failed call, where the platform keeps it, and whether that failure was a signal.
   The compiler reads them to tell an interrupted wait from a real failure. The names do not start with
   `sigil_`, because the analyzer reserves that prefix for the runtime and keeps extern declarations away
   from it. */
#include <errno.h>
#include <stdint.h>

int32_t platform_errno_value(void) {
#if defined(_WIN32)
    return _errno;
#elif defined(__linux__)
    return *__errno_location();
#else
    return *__error();
#endif
}

int32_t platform_errno_interrupted(void) {
    return platform_errno_value() == EINTR;
}
