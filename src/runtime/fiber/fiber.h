#ifndef SIGIL_FIBER_H
#define SIGIL_FIBER_H

/* Stackful coroutines for Tasks (SEP-023/040) and generators (SEP-041).
 *
 * Internal and unstable: only compiler-generated code and the runtime call
 * these functions. A fiber runs on its own C stack (1 MiB reserved with a guard
 * page, committed lazily by the OS). `resume` switches from the running context
 * into a fiber; `suspend` switches from the running fiber back to the context
 * that resumed it. Single thread: a fiber is always resumed on the thread that
 * created it. */

#include <stddef.h>
#include <stdint.h>

typedef struct sigil_fiber sigil_fiber;
typedef void (*sigil_fiber_entry)(void *argument);

/* Allocate a fiber that calls entry(argument) on its first resume. */
sigil_fiber *sigil_fiber_new(sigil_fiber_entry entry, void *argument);
/* Run the fiber until it suspends or its entry returns. Aborts if it is running or finished. */
void sigil_fiber_resume(sigil_fiber *fiber);
/* Return from the running fiber to its resumer. Aborts outside a fiber. */
void sigil_fiber_suspend(void);
/* The running fiber, or NULL on the thread's own stack. */
sigil_fiber *sigil_fiber_current(void);
uint8_t sigil_fiber_is_finished(const sigil_fiber *fiber);
/* Free a fiber that never started or has finished; aborts if it is suspended mid-body. */
void sigil_fiber_free(sigil_fiber *fiber);

#endif
