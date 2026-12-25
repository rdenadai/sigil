/* Included in each C file that UndefinedBehaviorSanitizer checks, so that the options hold in every environment. A
 * finding exits 99, as one of AddressSanitizer does. */
__attribute__((weak)) const char *__ubsan_default_options(void) {
    return "print_stacktrace=1:exitcode=99";
}
