#define _DEFAULT_SOURCE
#include "tls.h"

#include "net.h"

#include <openssl/err.h>
#include <openssl/ssl.h>
#include <openssl/x509v3.h>
#include <pthread.h>
#include <string.h>
#include <uv.h>

/* The TLS of std.network.net with OpenSSL 3 (SEP-072). See tls.h.
 *
 * OpenSSL reads and writes memory buffers here, so that libuv keeps the socket. */

typedef struct {
    tls_session head;
    SSL *ssl;
    BIO *incoming;
    BIO *outgoing;
    char *host;        /* of the server; NULL in a server */
    char refusal[200]; /* what is wrong with the certificate of the server, or empty */
    uint8_t speaks_tls; /* the first byte of the peer was one of TLS */
    uint8_t has_heard;
    uint8_t is_signer; /* the refusal is about a certificate that signs the one of the server */
} session;

static void *copy(const void *bytes, size_t size) {
    char *result = allocate(size + 1);
    memcpy(result, bytes, size);
    return result;
}

static void out_of_memory_if(int failed) {
    if (failed) sigil_abort_oom();
}

/* files */

/* OpenSSL would ask the terminal for the password of a key. */
static int no_password(char *buffer, int size, int writing, void *asked) {
    (void)buffer, (void)size, (void)writing;
    *(uint8_t *)asked = 1;
    return -1;
}

/* Say why a file is of no use. The first error is the cause of the others. */
static void file_problem(tls_settings *settings, const char *path, const char *expected) {
    unsigned long error = ERR_peek_error();
    char reason[128];
    if (ERR_SYSTEM_ERROR(error)) {
        snprintf(reason, sizeof(reason), "%s", uv_strerror(uv_translate_sys_error(ERR_GET_REASON(error))));
    } else {
        snprintf(reason, sizeof(reason), "it has no %s in PEM form", expected);
    }
    snprintf(settings->problem, sizeof(settings->problem), "cannot use '%s': %s", path, reason);
}

static SSL_CTX *new_context(const SSL_METHOD *method) {
    SSL_CTX *context = SSL_CTX_new(method);
    out_of_memory_if(context == NULL);
    SSL_CTX_set_min_proto_version(context, TLS1_2_VERSION);
    /* An idle connection then keeps no buffers. */
    SSL_CTX_set_mode(context, SSL_MODE_RELEASE_BUFFERS);
    /* After the greeting, a write never has to wait for the peer. */
    SSL_CTX_set_options(context, SSL_OP_NO_RENEGOTIATION);
    return context;
}

/* The settings of all clients that trust what the system trusts. Its certificates take several milliseconds to
 * read, so each process reads them once. */
static SSL_CTX *system_context(void) {
    static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
    static SSL_CTX *shared;
    pthread_mutex_lock(&lock);
    if (shared == NULL) {
        shared = new_context(TLS_client_method());
        SSL_CTX_set_default_verify_paths(shared);
    }
    SSL_CTX_up_ref(shared);
    pthread_mutex_unlock(&lock);
    return shared;
}

static void load_client(tls_settings *settings) {
    const char *trust = settings->files[0];
    if (trust == NULL) {
        settings->context = system_context();
        return;
    }
    SSL_CTX *context = settings->context = new_context(TLS_client_method());
    X509_STORE *store = SSL_CTX_get_cert_store(context);
    /* The file can name a server itself, and not only who signed its certificate. */
    X509_STORE_set_flags(store, X509_V_FLAG_PARTIAL_CHAIN);
    if (X509_STORE_load_file(store, trust) != 1) file_problem(settings, trust, "certificate");
}

static void load_server(tls_settings *settings) {
    SSL_CTX *context = settings->context = new_context(TLS_server_method());
    const char *certificate = settings->files[0];
    const char *key = settings->files[1];
    /* Each connection greets from the start. A client that only writes would otherwise leave a ticket unread, and
     * its system would then drop the connection with the last data. */
    SSL_CTX_set_num_tickets(context, 0);
    SSL_CTX_set_options(context, SSL_OP_NO_TICKET);
    SSL_CTX_set_session_cache_mode(context, SSL_SESS_CACHE_OFF);
    if (SSL_CTX_use_certificate_chain_file(context, certificate) != 1) {
        file_problem(settings, certificate, "certificate");
        return;
    }
    uint8_t needs_password = 0;
    SSL_CTX_set_default_passwd_cb(context, no_password);
    SSL_CTX_set_default_passwd_cb_userdata(context, &needs_password);
    if (SSL_CTX_use_PrivateKey_file(context, key, SSL_FILETYPE_PEM) == 1) return;
    if (needs_password) {
        snprintf(settings->problem, sizeof(settings->problem), "cannot use '%s': a password protects it", key);
        return;
    }
    unsigned long error = ERR_peek_error();
    if (ERR_GET_LIB(error) == ERR_LIB_X509 &&
        (ERR_GET_REASON(error) == X509_R_KEY_VALUES_MISMATCH || ERR_GET_REASON(error) == X509_R_KEY_TYPE_MISMATCH)) {
        snprintf(settings->problem, sizeof(settings->problem), "the key in '%s' is not for the certificate in '%s'",
                 key, certificate);
        return;
    }
    file_problem(settings, key, "private key");
}

static void load(tls_settings *settings) {
    ERR_clear_error();
    if (settings->is_server) {
        load_server(settings);
    } else {
        load_client(settings);
    }
    ERR_clear_error();
}

static void free_settings(tls_settings *settings) {
    SSL_CTX_free(settings->context);
    free(settings->files[0]);
    free(settings->files[1]);
    free(settings);
}

/* the certificate of the server */

static void write_date(char *date, size_t size, const ASN1_TIME *time) {
    struct tm parts;
    if (ASN1_TIME_to_tm(time, &parts) != 1) {
        snprintf(date, size, "an unknown date");
        return;
    }
    snprintf(date, size, "%04d-%02d-%02d", parts.tm_year + 1900, parts.tm_mon + 1, parts.tm_mday);
}

/* OpenSSL calls this for each certificate of the chain. Keep the first thing that is wrong with one. */
static int certificate_checked(int is_good, X509_STORE_CTX *check) {
    if (is_good) return 1;
    session *self = SSL_get_app_data((SSL *)X509_STORE_CTX_get_ex_data(check, SSL_get_ex_data_X509_STORE_CTX_idx()));
    const X509 *certificate = X509_STORE_CTX_get_current_cert(check);
    int error = X509_STORE_CTX_get_error(check);
    char date[32];
    char *what = self->refusal;
    size_t size = sizeof(self->refusal);
    self->is_signer = X509_STORE_CTX_get_error_depth(check) > 0;
    switch (error) {
        case X509_V_ERR_CERT_HAS_EXPIRED:
            write_date(date, sizeof(date), X509_get0_notAfter(certificate));
            snprintf(what, size, "ended on %s", date);
            break;
        case X509_V_ERR_CERT_NOT_YET_VALID:
            write_date(date, sizeof(date), X509_get0_notBefore(certificate));
            snprintf(what, size, "starts on %s", date);
            break;
        case X509_V_ERR_HOSTNAME_MISMATCH:
        case X509_V_ERR_IP_ADDRESS_MISMATCH: snprintf(what, size, "is for another name"); break;
        case X509_V_ERR_DEPTH_ZERO_SELF_SIGNED_CERT:
        case X509_V_ERR_SELF_SIGNED_CERT_IN_CHAIN:
        case X509_V_ERR_UNABLE_TO_GET_ISSUER_CERT:
        case X509_V_ERR_UNABLE_TO_GET_ISSUER_CERT_LOCALLY:
        case X509_V_ERR_UNABLE_TO_VERIFY_LEAF_SIGNATURE:
            self->is_signer = 0;
            snprintf(what, size, "comes from nobody that this program trusts");
            break;
        default:
            snprintf(what, size, "is not accepted: %s", X509_verify_cert_error_string(error));
            break;
    }
    return 0;
}

/* Ask for the certificate of this name or address, and tell the server which name it is. */
static void expect_host(session *self, const char *host) {
    self->host = copy(host, strlen(host));
    size_t length = strlen(host);
    /* 'example.com.' is the whole name of 'example.com'. */
    if (length > 1 && host[length - 1] == '.') self->host[length - 1] = '\0';
    X509_VERIFY_PARAM *wanted = SSL_get0_param(self->ssl);
    /* Browsers do not take the name from the subject any more. */
    X509_VERIFY_PARAM_set_hostflags(wanted, X509_CHECK_FLAG_NEVER_CHECK_SUBJECT | X509_CHECK_FLAG_NO_PARTIAL_WILDCARDS);
    if (X509_VERIFY_PARAM_set1_ip_asc(wanted, self->host) != 1) {
        out_of_memory_if(X509_VERIFY_PARAM_set1_host(wanted, self->host, 0) != 1);
        /* A name that is too long for the greeting fails the check later. */
        SSL_set_tlsext_host_name(self->ssl, self->host);
    }
    SSL_set_verify(self->ssl, SSL_VERIFY_PEER, certificate_checked);
    ERR_clear_error();
}

/* connections */

static tls_session *open_session(const tls_settings *settings, const char *host) {
    session *self = allocate(sizeof(*self));
    self->head.layer = settings->layer;
    self->ssl = SSL_new(settings->context);
    self->incoming = BIO_new(BIO_s_mem());
    self->outgoing = BIO_new(BIO_s_mem());
    out_of_memory_if(self->ssl == NULL || self->incoming == NULL || self->outgoing == NULL);
    SSL_set_bio(self->ssl, self->incoming, self->outgoing);
    SSL_set_app_data(self->ssl, self);
    if (settings->is_server) {
        SSL_set_accept_state(self->ssl);
    } else {
        SSL_set_connect_state(self->ssl);
        expect_host(self, host);
    }
    return &self->head;
}

static void free_session(tls_session *head) {
    session *self = (session *)head;
    SSL_free(self->ssl); /* and its buffers */
    free(self->host);
    free(self);
}

static void receive(tls_session *head, const void *bytes, size_t size) {
    session *self = (session *)head;
    size_t written;
    if (!self->has_heard) {
        /* A connection starts with a record of the greeting, or with an alert. */
        uint8_t first = *(const uint8_t *)bytes;
        self->has_heard = 1;
        self->speaks_tls = first == SSL3_RT_HANDSHAKE || first == SSL3_RT_ALERT;
    }
    out_of_memory_if(BIO_write_ex(self->incoming, bytes, size, &written) != 1 || written != size);
}

static const void *outgoing(tls_session *head, size_t *size) {
    char *bytes;
    long count = BIO_get_mem_data(((session *)head)->outgoing, &bytes);
    *size = count > 0 ? (size_t)count : 0;
    return bytes;
}

static void sent(tls_session *head) {
    (void)BIO_reset(((session *)head)->outgoing);
}

static void say(tls_problem *problem, const char *reason) {
    snprintf(problem->text, sizeof(problem->text), "TLS failed: %s", reason);
}

/* What a call of OpenSSL that did not succeed means. */
static tls_step step_of(session *self, int result, tls_problem *problem) {
    int kind = SSL_get_error(self->ssl, result);
    if (kind == SSL_ERROR_WANT_READ) return TLS_WAITS;
    if (kind == SSL_ERROR_ZERO_RETURN) return TLS_ENDED;
    if (self->refusal[0] != '\0') {
        snprintf(problem->text, sizeof(problem->text), "%sthe certificate of '%s' %s",
                 self->is_signer ? "a signer of " : "", self->host, self->refusal);
    } else if (self->has_heard && !self->speaks_tls) {
        say(problem, "the other side does not speak TLS");
    } else {
        const char *reason = ERR_reason_error_string(ERR_peek_error());
        say(problem, reason != NULL ? reason : "unknown error");
    }
    ERR_clear_error();
    return TLS_FAILED;
}

static tls_step greet(tls_session *head, tls_problem *problem) {
    session *self = (session *)head;
    ERR_clear_error();
    int result = SSL_do_handshake(self->ssl);
    if (result == 1) return TLS_DONE;
    tls_step step = step_of(self, result, problem);
    if (step != TLS_ENDED) return step;
    say(problem, "the other side ended the greeting");
    return TLS_FAILED;
}

static tls_step read_some(tls_session *head, void *buffer, size_t room, size_t *count, tls_problem *problem) {
    session *self = (session *)head;
    *count = 0;
    ERR_clear_error();
    while (*count < room) {
        size_t part;
        int result = SSL_read_ex(self->ssl, (char *)buffer + *count, room - *count, &part);
        if (result != 1) return step_of(self, result, problem);
        *count += part;
    }
    return TLS_DONE;
}

static tls_step write_all(tls_session *head, const void *bytes, size_t size, tls_problem *problem) {
    session *self = (session *)head;
    size_t written;
    ERR_clear_error();
    int result = SSL_write_ex(self->ssl, bytes, size, &written);
    return result == 1 ? TLS_DONE : step_of(self, result, problem);
}

static void say_goodbye(tls_session *head) {
    ERR_clear_error();
    SSL_shutdown(((session *)head)->ssl);
    ERR_clear_error();
}

static const tls_layer openssl_layer = {
    .load = load,
    .free_settings = free_settings,
    .open = open_session,
    .free_session = free_session,
    .receive = receive,
    .outgoing = outgoing,
    .sent = sent,
    .greet = greet,
    .read = read_some,
    .write = write_all,
    .say_goodbye = say_goodbye,
};

/* natives */

static void set_file(tls_settings *settings, int index, const sigil_string *path) {
    size_t length = (size_t)sigil_string_byte_length(path);
    if (length == 0) return;
    settings->files[index] = copy(sigil_string_bytes(path), length);
    if (strlen(settings->files[index]) != length) settings->wrong = "the name of a file must not have NUL characters";
}

static tls_settings *new_settings(uint8_t is_server, const sigil_string *first, const sigil_string *second) {
    tls_settings *settings = allocate(sizeof(*settings));
    settings->layer = &openssl_layer;
    settings->is_server = is_server;
    set_file(settings, 0, first);
    if (second != NULL) set_file(settings, 1, second);
    return settings;
}

/* The forms of net.connect and net.listen for a call that names a parameter of TLS. Its values can still ask for a
 * connection without it. */

sigil_task *sigil_tls_connect(const sigil_string *host, int32_t port, uint8_t tls, const sigil_string *trust) {
    if (!tls && sigil_string_byte_length(trust) == 0) return sigil_net_connect_with(host, port, NULL);
    tls_settings *settings = new_settings(0, trust, NULL);
    if (!tls) settings->wrong = "trust needs tls=true";
    return sigil_net_connect_with(host, port, settings);
}

sigil_task *sigil_tls_listen(const sigil_string *host, int32_t port, uint8_t shared, const sigil_string *certificate,
                             const sigil_string *key) {
    if (sigil_string_byte_length(certificate) == 0 && sigil_string_byte_length(key) == 0) {
        return sigil_net_listen_with(host, port, shared, NULL);
    }
    tls_settings *settings = new_settings(1, certificate, key);
    if (settings->files[0] == NULL || settings->files[1] == NULL) settings->wrong = "certificate and key go together";
    return sigil_net_listen_with(host, port, shared, settings);
}
