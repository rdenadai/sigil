#define _DEFAULT_SOURCE
#include "fiber.h"

#include "../runtime_internal.h"

#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

/* Windows Fibers are deferred (SEP-040); refuse to build rather than misbehave. */
#if defined(_WIN32)
#error "Sigil fibers are not implemented on Windows yet"
#elif !defined(__x86_64__) && !defined(__aarch64__)
#error "Sigil fibers support only x86-64 and aarch64"
#endif

#if defined(__SANITIZE_ADDRESS__)
#define SIGIL_FIBER_ASAN 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer)
#define SIGIL_FIBER_ASAN 1
#endif
#endif

#ifdef SIGIL_FIBER_ASAN
#include <sanitizer/asan_interface.h>
#include <sanitizer/common_interface_defs.h>
#define START_SWITCH(save, bottom, size) __sanitizer_start_switch_fiber((save), (bottom), (size))
#define FINISH_SWITCH(save, bottom, size) __sanitizer_finish_switch_fiber((save), (bottom), (size))
#else
#define START_SWITCH(save, bottom, size) ((void)(save), (void)(bottom), (void)(size))
#define FINISH_SWITCH(save, bottom, size) ((void)(save), (void)(bottom), (void)(size))
#endif

/* ThreadSanitizer needs to know which stack runs, too. */
#ifdef __SANITIZE_THREAD__
#include <sanitizer/tsan_interface.h>
#define TSAN_NEW(fiber) ((fiber)->tsan = __tsan_create_fiber(0))
#define TSAN_SWITCH(from, to) ((from)->tsan = __tsan_get_current_fiber(), __tsan_switch_to_fiber((to)->tsan, 0))
#define TSAN_FREE(fiber) __tsan_destroy_fiber((fiber)->tsan)
#else
#define TSAN_NEW(fiber) ((void)(fiber))
#define TSAN_SWITCH(from, to) ((void)(from), (void)(to))
#define TSAN_FREE(fiber) ((void)(fiber))
#endif

#define SIGIL_FIBER_STACK_SIZE ((size_t)1 << 20)
/* Unmapped space below the stack: a multiple of every page size, wide enough that a large frame cannot skip it. */
#define SIGIL_FIBER_GUARD_SIZE ((size_t)1 << 16)
#define SIGIL_SIGNAL_STACK_SIZE ((size_t)1 << 16)
/* Finished stacks kept for reuse: mapping a fresh stack costs several system calls. */
#define SIGIL_FIBER_STACK_CACHE 16

enum { FIBER_NEW, FIBER_SUSPENDED, FIBER_RUNNING, FIBER_FINISHED };

struct sigil_fiber {
    void *stack_pointer;
    /* The context that resumed this fiber; suspend and finish return to it. */
    sigil_fiber *resumer;
    sigil_fiber_entry entry;
    void *argument;
    void *mapping;
    size_t mapping_size;
    const void *stack_bottom;
    size_t stack_size;
    void *fake_stack;
#ifdef __SANITIZE_THREAD__
    void *tsan;
#endif
    uint8_t state;
};

#define HIDDEN __attribute__((visibility("hidden")))

/* Saves callee-saved registers on the current stack, stores the stack pointer
 * in *save, then loads `load` and restores the registers saved there. */
HIDDEN void sigil_fiber_swap_context(void **save, void *load);
HIDDEN void sigil_fiber_trampoline(void);
HIDDEN __attribute__((used, noreturn)) void sigil_fiber_start(sigil_fiber *fiber);

#if defined(__APPLE__)
#define ASM_FUNCTION(name) ".globl _" #name "\n.private_extern _" #name "\n_" #name ":\n"
#define ASM_SYMBOL(name) "_" #name
#else
#define ASM_FUNCTION(name) ".globl " #name "\n.hidden " #name "\n.type " #name ",@function\n" #name ":\n"
#define ASM_SYMBOL(name) #name
#endif

#if defined(__x86_64__)
/* System V: rbx, rbp, r12-r15, MXCSR and the x87 control word are callee-saved. */
__asm__(".text\n"
        ".p2align 4\n" ASM_FUNCTION(sigil_fiber_swap_context)
        "pushq %rbp\n"
        "pushq %rbx\n"
        "pushq %r12\n"
        "pushq %r13\n"
        "pushq %r14\n"
        "pushq %r15\n"
        "subq $8, %rsp\n"
        "stmxcsr (%rsp)\n"
        "fnstcw 4(%rsp)\n"
        "movq %rsp, (%rdi)\n"
        "movq %rsi, %rsp\n"
        "ldmxcsr (%rsp)\n"
        "fldcw 4(%rsp)\n"
        "addq $8, %rsp\n"
        "popq %r15\n"
        "popq %r14\n"
        "popq %r13\n"
        "popq %r12\n"
        "popq %rbx\n"
        "popq %rbp\n"
        "ret\n"
        ".p2align 4\n" ASM_FUNCTION(sigil_fiber_trampoline)
        "movq %rbx, %rdi\n"
        "call " ASM_SYMBOL(sigil_fiber_start) "\n"
        "ud2\n");

enum { FRAME_WORDS = 8 };

static void **initial_frame(sigil_fiber *fiber, char *top) {
    /* After the final `ret`, rsp is 16-byte aligned for the trampoline's call. */
    void **frame = (void **)(top - 16) - FRAME_WORDS;
    ((uint32_t *)frame)[0] = 0x1F80u; /* MXCSR: all exceptions masked */
    ((uint32_t *)frame)[1] = 0x037Fu; /* x87 control word */
    for (int index = 1; index < 5; ++index) frame[index] = NULL;
    frame[5] = fiber; /* rbx */
    frame[6] = NULL;  /* rbp: end of the frame chain */
    frame[7] = (void *)sigil_fiber_trampoline;
    return frame;
}
#else
/* AAPCS64: x19-x28, the frame pointer, the link register and d8-d15 are callee-saved. */
__asm__(".text\n"
        ".p2align 4\n" ASM_FUNCTION(sigil_fiber_swap_context)
        "sub sp, sp, #160\n"
        "stp x19, x20, [sp, #0]\n"
        "stp x21, x22, [sp, #16]\n"
        "stp x23, x24, [sp, #32]\n"
        "stp x25, x26, [sp, #48]\n"
        "stp x27, x28, [sp, #64]\n"
        "stp x29, x30, [sp, #80]\n"
        "stp d8, d9, [sp, #96]\n"
        "stp d10, d11, [sp, #112]\n"
        "stp d12, d13, [sp, #128]\n"
        "stp d14, d15, [sp, #144]\n"
        "mov x9, sp\n"
        "str x9, [x0]\n"
        "mov sp, x1\n"
        "ldp x19, x20, [sp, #0]\n"
        "ldp x21, x22, [sp, #16]\n"
        "ldp x23, x24, [sp, #32]\n"
        "ldp x25, x26, [sp, #48]\n"
        "ldp x27, x28, [sp, #64]\n"
        "ldp x29, x30, [sp, #80]\n"
        "ldp d8, d9, [sp, #96]\n"
        "ldp d10, d11, [sp, #112]\n"
        "ldp d12, d13, [sp, #128]\n"
        "ldp d14, d15, [sp, #144]\n"
        "add sp, sp, #160\n"
        "ret\n"
        ".p2align 4\n" ASM_FUNCTION(sigil_fiber_trampoline)
        "mov x0, x19\n"
        "bl " ASM_SYMBOL(sigil_fiber_start) "\n"
        "brk #0\n");

enum { FRAME_WORDS = 20 };

static void **initial_frame(sigil_fiber *fiber, char *top) {
    void **frame = (void **)top - FRAME_WORDS;
    for (int index = 0; index < FRAME_WORDS; ++index) frame[index] = NULL;
    frame[0] = fiber;                           /* x19 */
    frame[11] = (void *)sigil_fiber_trampoline; /* x30: the first `ret` enters the trampoline */
    return frame;
}
#endif

/* The thread's own stack, as a context fibers return to. Its bounds are only known under ASan. */
static _Thread_local sigil_fiber thread_context;
static _Thread_local sigil_fiber *running;
static _Thread_local void *stack_cache[SIGIL_FIBER_STACK_CACHE];
static _Thread_local int cached_stacks;

static sigil_fiber *running_context(void) {
    return running == NULL ? &thread_context : running;
}

sigil_fiber *sigil_fiber_current(void) {
    return running == &thread_context ? NULL : running;
}

uint8_t sigil_fiber_is_finished(const sigil_fiber *fiber) {
    return fiber->state == FIBER_FINISHED;
}

/* Explains a fault in the running fiber's guard, then lets the signal end the process as it would have. */
static void report_fault(int signal_number, siginfo_t *info, void *context) {
    (void)context;
    static const char message[] = "stack overflow in a Task, a generator or a worker\n";
    const sigil_fiber *fiber = sigil_fiber_current();
    uintptr_t address = (uintptr_t)info->si_addr;
    if (fiber != NULL && address >= (uintptr_t)fiber->mapping && address < (uintptr_t)fiber->stack_bottom) {
        ssize_t written = write(STDERR_FILENO, message, sizeof(message) - 1);
        (void)written;
    }
    signal(signal_number, SIG_DFL);
    raise(signal_number);
}

static _Thread_local void *signal_stack;

/* The handler needs a stack of its own, per thread. A handler that is already set, such as ASan's, stays. */
static void install_fault_report(void) {
    static _Thread_local uint8_t installed;
    if (installed) return;
    installed = 1;
    stack_t stack;
    if (sigaltstack(NULL, &stack) != 0) return;
    if (stack.ss_flags & SS_DISABLE) {
        void *memory = mmap(NULL, SIGIL_SIGNAL_STACK_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (memory == MAP_FAILED) return;
        stack = (stack_t){.ss_sp = memory, .ss_size = SIGIL_SIGNAL_STACK_SIZE};
        if (sigaltstack(&stack, NULL) != 0) return;
        signal_stack = memory;
    }
    /* macOS reports a protected page as SIGBUS. */
    static const int signals[] = {SIGSEGV, SIGBUS};
    for (size_t index = 0; index < sizeof(signals) / sizeof(*signals); ++index) {
        struct sigaction action;
        if (sigaction(signals[index], NULL, &action) != 0 || (action.sa_flags & SA_SIGINFO) ||
            action.sa_handler != SIG_DFL) {
            continue;
        }
        action = (struct sigaction){.sa_sigaction = report_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
        sigemptyset(&action.sa_mask);
        sigaction(signals[index], &action, NULL);
    }
}

static size_t mapping_size_of(size_t stack_size) {
    return stack_size + SIGIL_FIBER_GUARD_SIZE;
}

void sigil_fiber_thread_start(void) {
    install_fault_report();
}

/* NULL with `errno` when the system has no memory for it. */
static void *map_stack(size_t mapping_size) {
    if (mapping_size == mapping_size_of(SIGIL_FIBER_STACK_SIZE) && cached_stacks > 0) return stack_cache[--cached_stacks];
    install_fault_report();
    int flags = MAP_PRIVATE | MAP_ANONYMOUS;
#ifdef MAP_NORESERVE
    flags |= MAP_NORESERVE;
#endif
#ifdef MAP_STACK
    flags |= MAP_STACK;
#endif
    /* Pages are committed on first touch; the lowest ones stay unmapped as a guard. */
    void *mapping = mmap(NULL, mapping_size, PROT_READ | PROT_WRITE, flags, -1, 0);
    if (mapping == MAP_FAILED) return NULL;
    if (mprotect(mapping, SIGIL_FIBER_GUARD_SIZE, PROT_NONE) == 0) return mapping;
    int error = errno;
    munmap(mapping, mapping_size);
    errno = error;
    return NULL;
}

sigil_fiber *sigil_fiber_new(sigil_fiber_entry entry, void *argument) {
    sigil_fiber *fiber = sigil_fiber_new_sized(entry, argument, SIGIL_FIBER_STACK_SIZE);
    if (fiber == NULL) {
        sigil_report("no stack for a Task or a generator: %s", strerror(errno));
        sigil_stop(SIGIL_ABORT);
    }
    return fiber;
}

sigil_fiber *sigil_fiber_new_sized(sigil_fiber_entry entry, void *argument, size_t stack_size) {
    if (entry == NULL) abort();
    size_t mapping_size = mapping_size_of(stack_size);
    void *mapping = map_stack(mapping_size);
    if (mapping == NULL) return NULL;
    sigil_fiber *fiber = calloc(1, sizeof(*fiber));
    if (fiber == NULL) sigil_abort_oom();
    fiber->entry = entry;
    fiber->argument = argument;
    fiber->mapping = mapping;
    fiber->mapping_size = mapping_size;
    fiber->stack_bottom = (char *)mapping + SIGIL_FIBER_GUARD_SIZE;
    fiber->stack_size = stack_size;
    fiber->stack_pointer = initial_frame(fiber, (char *)mapping + mapping_size);
    fiber->state = FIBER_NEW;
    TSAN_NEW(fiber);
    return fiber;
}

void sigil_fiber_start(sigil_fiber *fiber) {
    FINISH_SWITCH(NULL, &fiber->resumer->stack_bottom, &fiber->resumer->stack_size);
    fiber->entry(fiber->argument);
    fiber->state = FIBER_FINISHED;
    sigil_fiber *resumer = fiber->resumer;
    running = resumer;
    /* A NULL save slot tells ASan this stack is gone for good. */
    START_SWITCH(NULL, resumer->stack_bottom, resumer->stack_size);
    TSAN_SWITCH(fiber, resumer);
    sigil_fiber_swap_context(&fiber->stack_pointer, resumer->stack_pointer);
    abort();
}

void sigil_fiber_resume(sigil_fiber *fiber) {
    if (fiber->state != FIBER_NEW && fiber->state != FIBER_SUSPENDED) abort();
    sigil_fiber *self = running_context();
    fiber->resumer = self;
    fiber->state = FIBER_RUNNING;
    running = fiber;
    START_SWITCH(&self->fake_stack, fiber->stack_bottom, fiber->stack_size);
    TSAN_SWITCH(self, fiber);
    sigil_fiber_swap_context(&self->stack_pointer, fiber->stack_pointer);
    FINISH_SWITCH(self->fake_stack, NULL, NULL);
}

void sigil_fiber_suspend(void) {
    sigil_fiber *fiber = sigil_fiber_current();
    if (fiber == NULL) abort();
    sigil_fiber *resumer = fiber->resumer;
    fiber->state = FIBER_SUSPENDED;
    running = resumer;
    START_SWITCH(&fiber->fake_stack, resumer->stack_bottom, resumer->stack_size);
    TSAN_SWITCH(fiber, resumer);
    sigil_fiber_swap_context(&fiber->stack_pointer, resumer->stack_pointer);
    /* Resumed, possibly from another context: record where to return next. */
    FINISH_SWITCH(fiber->fake_stack, &fiber->resumer->stack_bottom, &fiber->resumer->stack_size);
}

void sigil_fiber_abandon(void) {
    sigil_fiber *fiber = running_context();
    if (fiber == &thread_context) abort();
    running = &thread_context;
    START_SWITCH(NULL, thread_context.stack_bottom, thread_context.stack_size);
    TSAN_SWITCH(fiber, &thread_context);
    sigil_fiber_swap_context(&fiber->stack_pointer, thread_context.stack_pointer);
    abort();
}

void sigil_fiber_thread_end(void) {
    while (cached_stacks > 0) munmap(stack_cache[--cached_stacks], mapping_size_of(SIGIL_FIBER_STACK_SIZE));
    if (signal_stack == NULL) return;
    stack_t none = {.ss_flags = SS_DISABLE};
    sigaltstack(&none, NULL);
    munmap(signal_stack, SIGIL_SIGNAL_STACK_SIZE);
    signal_stack = NULL;
}

void sigil_fiber_free(sigil_fiber *fiber) {
    if (fiber == NULL) return;
    if (fiber->state != FIBER_NEW && fiber->state != FIBER_FINISHED) abort();
    sigil_fiber_discard(fiber);
}

void sigil_fiber_discard(sigil_fiber *fiber) {
#ifdef SIGIL_FIBER_ASAN
    __asan_unpoison_memory_region(fiber->stack_bottom, fiber->stack_size);
#endif
    TSAN_FREE(fiber);
    if (fiber->stack_size == SIGIL_FIBER_STACK_SIZE && cached_stacks < SIGIL_FIBER_STACK_CACHE) {
        stack_cache[cached_stacks++] = fiber->mapping;
    } else {
        munmap(fiber->mapping, fiber->mapping_size);
    }
    free(fiber);
}
