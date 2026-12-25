#ifndef SIGIL_STD_NET_H
#define SIGIL_STD_NET_H

#include "../../tasks/tasks.h"
#include "tls.h"

/* The Tasks of net.connect and net.listen, with TLS unless `tls` is NULL. They free it. */
sigil_task *sigil_net_connect_with(const sigil_string *host, int32_t port, tls_settings *tls);
sigil_task *sigil_net_listen_with(const sigil_string *host, int32_t port, uint8_t shared, tls_settings *tls);

#endif
