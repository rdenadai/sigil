/* The reports of a failed contract clause. */

#include "runtime_internal.h"

#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <io.h>
#define write _write
#define STDERR_FILENO 2
#else
#include <unistd.h>
#endif

/* The place of the call that starts now. A direct call sets it after its arguments, and the function that checks a
   `requires` takes it first, so it never names another call. */
static _Thread_local const char *calling_place;
/* The clause that runs now, for the report of a stop inside of it. */
static _Thread_local const char *running_clause;

void sigil_contract_call(const char *place) {
    calling_place = place;
}

const char *sigil_contract_take_call(void) {
    const char *place = calling_place;
    calling_place = NULL;
    return place;
}

static void put_error(const char *text) {
    size_t length = strlen(text);
    if (write(STDERR_FILENO, text, (unsigned)length) < 0) return;
}

void sigil_contract_report_clause(void) {
    const char *clause = running_clause;
    if (clause == NULL) return;
    running_clause = NULL;
    put_error("inside contract: ");
    put_error(clause);
    put_error("\n");
}

static void report_signal(int number) {
    sigil_contract_report_clause();
    signal(number, SIG_DFL);
    raise(number);
}

/* An invalid operation stops the program with a trap, an abort or an exit, and none of them returns here. */
const char *sigil_contract_enter(const char *clause) {
    static atomic_flag ready = ATOMIC_FLAG_INIT;
    const char *outer = running_clause;
    if (!atomic_flag_test_and_set(&ready)) {
        const int stops[] = {SIGILL, SIGABRT, SIGFPE};
        for (size_t index = 0; index < sizeof stops / sizeof *stops; ++index) {
            void (*previous)(int) = signal(stops[index], report_signal);
            /* A program or a sanitizer that has its own handler keeps it. */
            if (previous != SIG_DFL && previous != SIG_ERR) signal(stops[index], previous);
        }
        atexit(sigil_contract_report_clause);
    }
    running_clause = clause;
    return outer;
}

void sigil_contract_leave(const char *outer) {
    running_clause = outer;
}

/* `place` names the call of a `requires`, or the literal that an `invariant` rejects. */
void sigil_contract_fail(const char *message, const char *place_name, const char *place, const char *blame) {
    /* Keep the output printed before the failure: abort does not flush stdio. */
    fflush(stdout);
    fprintf(stderr, "contract violated: %s\n", message);
    if (place != NULL) fprintf(stderr, "  %s: %s\n", place_name, place);
    fprintf(stderr, "  blame: %s\n", blame);
    fflush(stderr);
    abort();
}
