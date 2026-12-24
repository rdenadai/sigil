#ifndef SIGIL_PORT_H
#define SIGIL_PORT_H

#include <stdint.h>

/* How another thread wakes a runtime. No thread touches a Task or a Sigil value of another worker: it leaves a
 * wake at the port of that worker, whose event loop runs it. */

typedef struct sigil_port sigil_port;

typedef struct sigil_wake {
    struct sigil_wake *next;
    /* Called on the thread of the port. It owns the wake. */
    void (*run)(struct sigil_wake *wake);
    /* Called instead of `run` when the worker has trapped: free the wake, and touch no Task. */
    void (*drop)(struct sigil_wake *wake);
} sigil_wake;

/* The port of this thread, made on its event loop by the first call. The caller borrows it. */
sigil_port *sigil_port_here(void);
void sigil_port_retain(sigil_port *port);
void sigil_port_release(sigil_port *port);
/* Return 0, and leave the wake to the caller, when the worker of the port has ended. */
uint8_t sigil_port_post(sigil_port *port, sigil_wake *wake);
/* The port of this thread, or NULL. */
const sigil_port *sigil_port_known(void);
/* Refuse every wake from now on, and drop those that came. */
void sigil_port_abandon(void);

#endif
