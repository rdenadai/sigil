#ifndef SIGIL_FIBER_H
#define SIGIL_FIBER_H

/* Stackful coroutines for Tasks (SEP-023/040) and generators (SEP-041).
 *
 * Internal and unstable: only compiler-generated code and the runtime call
 * these functions. A fiber runs on its own C stack (1 MiB reserved with a guard
 * page, committed lazily by the OS). `resume` switches from the running context
 * into a fiber; `suspend` switches from the running fiber back to the context
 * that resumed it. Single thread: a fiber is always resumed on the thread that
 * created it, and each worker thread has fibers of its own.
 *
 * A new fiber starts with the default floating-point control state (MXCSR 0x1F80
 * and x87 control word 0x037F on x86-64), not its creator's; each fiber then keeps
 * its own across switches. x86-64 CET shadow stacks are not supported by the custom
 * switch. Linked Sigil programs never enable them: the llc object carries no SHSTK
 * property, so the linker drops it from the executable. */

#include "../portability.h"
#include <stddef.h>
#include <stdint.h>

typedef struct sigil_fiber sigil_fiber;
typedef void (*sigil_fiber_entry)(void *argument);

/* Allocate a fiber that calls entry(argument) on its first resume. */
sigil_fiber *sigil_fiber_new(sigil_fiber_entry entry, void *argument);
sigil_fiber *sigil_fiber_new_generator(sigil_fiber_entry entry, void *argument);
/* The same with a stack of `stack_size` bytes, a multiple of the page size, or NULL with `errno` when the
 * system has no memory for it. Another thread may run the fiber, after sigil_fiber_thread_start. */
sigil_fiber *sigil_fiber_new_sized(sigil_fiber_entry entry, void *argument, size_t stack_size);
/* Run the fiber until it suspends or its entry returns. Aborts if it is running or finished. */
void sigil_fiber_resume(sigil_fiber *fiber);
/* Return from the running fiber to its resumer. Aborts outside a fiber. */
void sigil_fiber_suspend(void);
/* The running fiber, or NULL on the thread's own stack. */
sigil_fiber *sigil_fiber_current(void);
uint8_t sigil_fiber_is_finished(const sigil_fiber *fiber);
/* Free a fiber that never started or has finished; aborts if it is suspended mid-body. */
void sigil_fiber_free(sigil_fiber *fiber);
/* Leave every fiber of this thread as it is and go back to the thread's own stack, after the resume that
 * is active there. Nothing may resume or free the fibers that were running. */
SIGIL_NORETURN void sigil_fiber_abandon(void);
/* Free a fiber that sigil_fiber_abandon left. */
void sigil_fiber_discard(sigil_fiber *fiber);
/* Prepare a thread for a fiber that another thread made. */
void sigil_fiber_thread_start(void);
/* Release what fibers keep for the thread, before the thread ends. */
void sigil_fiber_thread_end(void);

#endif
