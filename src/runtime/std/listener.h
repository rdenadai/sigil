#ifndef SIGIL_STD_LISTENER_H
#define SIGIL_STD_LISTENER_H

#include "tls.h"

#include <stdint.h>
#include <sys/socket.h>

/* The TCP servers of std.network.net (SEP-064). Everything here runs on the loop thread. */

typedef struct sigil_listener sigil_listener;

/* Listen at the address, or give NULL and the libuv status. The caller has the only reference. With `shared`, other
 * listeners of this user that say so can have the same port. */
sigil_listener *sigil_listener_open(const struct sockaddr *address, uint8_t shared, int *status);
/* Speak TLS with every client. The listener frees the settings. */
void sigil_listener_secure(sigil_listener *listener, tls_settings *tls);
void sigil_listener_retain(sigil_listener *listener);
/* The last release stops the listener. A Task in accept has a reference too. */
void sigil_listener_release(sigil_listener *listener);

#endif
