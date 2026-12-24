#include "runtime_internal.h"

/* A string passed to C as `char *`: a NUL-terminated copy that the caller frees after the call. */
char *sigil_ffi_cstring(const sigil_string *value) {
    uint64_t length = sigil_string_byte_length(value);
    if (length > 0 && memchr(sigil_string_bytes(value), 0, (size_t)length) != NULL) {
        sigil_report("string passed to C contains a NUL byte");
        sigil_stop(SIGIL_ABORT);
    }
    return sigil_string_to_cstr(value);
}

/* `string(c)` copies a borrowed C string; invalid UTF-8 becomes U+FFFD, as for input(). */
sigil_string *sigil_ffi_string(const char *value) {
    if (value == NULL) {
        sigil_report("cannot convert a null cstring to string");
        sigil_stop(SIGIL_ABORT);
    }
    return sigil_string_from_input((const uint8_t *)value, strlen(value));
}
