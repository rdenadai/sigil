#define _DEFAULT_SOURCE
#include "../portability.h"
#include "port.h"

#include "../runtime_internal.h"
#include "../tasks/tasks.h"

#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <uv.h>

struct sigil_port {
    atomic_uint references;
    pthread_mutex_t lock;
    uint8_t open;
    sigil_wake *first;
    sigil_wake *last;
    uv_async_t async;
};

static SIGIL_THREAD_LOCAL sigil_port *here;

void sigil_port_retain(sigil_port *port) {
    atomic_fetch_add(&port->references, 1);
}

void sigil_port_release(sigil_port *port) {
    if (atomic_fetch_sub(&port->references, 1) > 1) return;
    pthread_mutex_destroy(&port->lock);
    free(port);
}

static sigil_wake *take_wakes(sigil_port *port, uint8_t open) {
    pthread_mutex_lock(&port->lock);
    sigil_wake *wakes = port->first;
    port->first = port->last = NULL;
    port->open = open;
    pthread_mutex_unlock(&port->lock);
    return wakes;
}

static void run_wakes(sigil_wake *wake) {
    while (wake != NULL) {
        sigil_wake *next = wake->next;
        wake->run(wake);
        wake = next;
    }
}

static void woken(uv_async_t *async) {
    run_wakes(take_wakes(async->data, 1));
}

static void async_closed(uv_handle_t *handle) {
    sigil_port_release(handle->data);
}

/* Every Task has finished, so the wakes that are left only free themselves. */
static void close_port(void) {
    if (here == NULL) return;
    sigil_port *port = here;
    here = NULL;
    run_wakes(take_wakes(port, 0));
    uv_close((uv_handle_t *)&port->async, async_closed);
}

void sigil_port_abandon(void) {
    if (here == NULL) return;
    sigil_port *port = here;
    /* From here on no other thread sends to the loop. */
    sigil_wake *wake = take_wakes(port, 0);
    here = NULL;
    while (wake != NULL) {
        sigil_wake *next = wake->next;
        wake->drop(wake);
        wake = next;
    }
    uv_close((uv_handle_t *)&port->async, async_closed);
}

const sigil_port *sigil_port_known(void) {
    return here;
}

sigil_port *sigil_port_here(void) {
    if (here != NULL) return here;
    uv_loop_t *loop = sigil_uv_loop();
    sigil_port *port = calloc(1, sizeof(*port));
    if (port == NULL) sigil_abort_oom();
    if (pthread_mutex_init(&port->lock, NULL) != 0) abort();
    atomic_init(&port->references, 1);
    port->open = 1;
    int error = uv_async_init(loop, &port->async, woken);
    if (error != 0) {
        sigil_port_release(port);
        sigil_report("cannot open an event loop: %s", uv_strerror(error));
        sigil_stop(SIGIL_ABORT);
    }
    port->async.data = port;
    sigil_uv_before_close(close_port);
    here = port;
    return port;
}

uint8_t sigil_port_post(sigil_port *port, sigil_wake *wake) {
    wake->next = NULL;
    pthread_mutex_lock(&port->lock);
    uint8_t open = port->open;
    if (open) {
        *(port->last != NULL ? &port->last->next : &port->first) = wake;
        port->last = wake;
        /* Under the lock: the loop closes the handle only after it has closed the port. */
        uv_async_send(&port->async);
    }
    pthread_mutex_unlock(&port->lock);
    return open;
}
