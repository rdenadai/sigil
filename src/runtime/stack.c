#ifndef _GNU_SOURCE
#define _GNU_SOURCE /* The registers in ucontext_t. */
#endif
#include "runtime_internal.h"

/* The report of a stack overflow. Nothing checks the stack while a program runs: the access below it faults, and a
 * handler on a stack of its own explains the signal, which then ends the process as it would without a handler. */

#if defined(_WIN32)
void sigil_stack_watch(void) {}
#else

#include <signal.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/auxv.h>
#include <ucontext.h>
#endif

#define SIGNAL_STACK_SIZE ((size_t)1 << 16)
/* How far below the stack pointer a function can touch its frame, and how large a frame can be. */
#define BELOW_POINTER ((uintptr_t)1 << 16)
#define LARGEST_FRAME ((uintptr_t)16 << 20)

uint8_t (*SIGIL_ATOMIC sigil_fiber_overflowed)(uintptr_t address);

static uintptr_t main_stack_top;
static SIGIL_THREAD_LOCAL uint8_t is_main_thread;
static SIGIL_THREAD_LOCAL void *mapped_stack;

static uintptr_t stack_pointer_of(const void *context) {
#if defined(__linux__) && defined(__x86_64__)
    return (uintptr_t)((const ucontext_t *)context)->uc_mcontext.gregs[REG_RSP];
#elif defined(__linux__) && defined(__aarch64__)
    return (uintptr_t)((const ucontext_t *)context)->uc_mcontext.sp;
#else
    (void)context;
    return 0;
#endif
}

/* The system maps every page from the stack pointer up to the top, and grows the stack for an access just below it.
 * So a page that is missing there is one that the limit of the stack refused. A stack pointer farther from the top than
 * the limit belongs to another stack, which a C library can have. */
static int main_stack_overflowed(uintptr_t address, uintptr_t pointer) {
    if (!is_main_thread || pointer == 0 || pointer >= main_stack_top) return 0;
    struct rlimit limit;
    if (getrlimit(RLIMIT_STACK, &limit) != 0) return 0;
    if (limit.rlim_cur != RLIM_INFINITY && main_stack_top - pointer > limit.rlim_cur + LARGEST_FRAME) return 0;
    return address >= pointer - BELOW_POINTER && address < main_stack_top && address < pointer + LARGEST_FRAME;
}

static void write_all(int file, const char *bytes, size_t count) {
    while (count > 0) {
        ssize_t written = write(file, bytes, count);
        if (written <= 0) return;
        bytes += written;
        count -= (size_t)written;
    }
}

/* Write the output that waits in the buffer of stdout.
 *
 * `fflush` is not safe here: the fault can be inside of stdio or malloc. This only reads two pointers of the buffer and
 * calls `write`, so it cannot corrupt anything. stdio moves the end pointer after it copied the bytes, and touches no
 * new page of the stack between a write of the buffer and its reset, so the bytes between the pointers are complete and
 * not yet written. `ftrylockfile` is one atomic exchange: it keeps other threads out, and succeeds when this thread was
 * printing. A thread that prints for longer than the short wait, as into a full pipe, keeps its buffer. The lock stays
 * taken, so nothing writes the same bytes again before the process ends. */
static void write_waiting_output(void) {
#ifdef __GLIBC__
    for (int attempt = 0; attempt < 100; ++attempt) {
        if (ftrylockfile(stdout) == 0) {
            write_all(stdout->_fileno, stdout->_IO_write_base, (size_t)(stdout->_IO_write_ptr - stdout->_IO_write_base));
            return;
        }
        nanosleep(&(struct timespec){.tv_nsec = 1000000}, NULL);
    }
#endif
}

static void report_fault(int number, siginfo_t *info, void *context) {
    static const char on_fiber[] = "Runtime error: stack overflow in a Task, a generator or a worker\n";
    static const char on_main[] = "Runtime error: stack overflow\n";
    uintptr_t address = (uintptr_t)info->si_addr;
    int from_fault = info->si_code > 0;
    uint8_t (*fiber_overflowed)(uintptr_t) = sigil_fiber_overflowed;
    int fiber = from_fault && fiber_overflowed != NULL && fiber_overflowed(address);
    if (fiber || (from_fault && main_stack_overflowed(address, stack_pointer_of(context)))) {
        signal(SIGPIPE, SIG_IGN); /* A closed pipe must not change how the process ends. */
        write_waiting_output();
        write_all(STDERR_FILENO, fiber ? on_fiber : on_main, (fiber ? sizeof(on_fiber) : sizeof(on_main)) - 1);
        sigil_contract_report_clause();
    }
    /* The access runs again and faults under the default action. A signal that was sent must be sent again. */
    signal(number, SIG_DFL);
    if (!from_fault) raise(number);
}

/* A handler that is already set, such as the one of ASan or of a C library, stays. */
static void install_handler(int number) {
    struct sigaction action;
    if (sigaction(number, NULL, &action) != 0 || (action.sa_flags & SA_SIGINFO) || action.sa_handler != SIG_DFL) return;
    action = (struct sigaction){.sa_sigaction = report_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
    sigemptyset(&action.sa_mask);
    sigaction(number, &action, NULL);
}

/* Give the handler its stack on this thread. */
static void watch(void *memory) {
    stack_t stack;
    if (sigaltstack(NULL, &stack) != 0) return;
    if (stack.ss_flags & SS_DISABLE) {
        if (memory == NULL) {
            memory = mmap(NULL, SIGNAL_STACK_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (memory == MAP_FAILED) return;
            mapped_stack = memory;
        }
        stack = (stack_t){.ss_sp = memory, .ss_size = SIGNAL_STACK_SIZE};
        if (sigaltstack(&stack, NULL) != 0) return;
    }
    install_handler(SIGSEGV);
    install_handler(SIGBUS); /* macOS reports a protected page with it. */
}

void sigil_stack_watch(void) {
    static SIGIL_ALIGNAS(16) char memory[SIGNAL_STACK_SIZE];
#ifdef __linux__
    /* The name of the program is the last text above the first frame. */
    main_stack_top = getauxval(AT_EXECFN);
    is_main_thread = 1;
#endif
    watch(memory);
}

void sigil_stack_watch_thread(void) {
    static SIGIL_THREAD_LOCAL uint8_t watched;
    if (watched) return;
    watched = 1;
    watch(NULL);
}

void sigil_stack_leave_thread(void) {
    if (mapped_stack == NULL) return;
    stack_t none = {.ss_flags = SS_DISABLE};
    sigaltstack(&none, NULL);
    munmap(mapped_stack, SIGNAL_STACK_SIZE);
    mapped_stack = NULL;
}
#endif
