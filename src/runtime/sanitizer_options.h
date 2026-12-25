/* Included in each C file that a sanitizer checks, so that the options hold in every environment. A finding ends the
 * program with status 99, whichever sanitizer it comes from. ASAN_OPTIONS and UBSAN_OPTIONS go before these. */
__attribute__((weak)) const char *__asan_default_options(void) {
    return "exitcode=99:print_legend=0";
}

__attribute__((weak)) const char *__ubsan_default_options(void) {
    return "print_stacktrace=1:exitcode=99";
}
