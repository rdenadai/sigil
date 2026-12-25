#include "../../lists_internal.h"
#include "../results.h"

#include <openssl/evp.h>
#include <openssl/rand.h>

/* The passwords of std.files.digest, with OpenSSL 3. */

enum { SALT_SIZE = 16, KEY_SIZE = 32 };

static sigil_list *bytes_list(const uint8_t *bytes, size_t size, const sigil_type_ops *byte_ops) {
    sigil_list *made = sigil_list_new(byte_ops, bytes, size);
    if (made == NULL) sigil_abort_oom();
    return made;
}

sigil_list *sigil_password_salt(const sigil_type_ops *byte_ops) {
    uint8_t salt[SALT_SIZE];
    if (RAND_bytes(salt, SALT_SIZE) != 1) {
        fputs("Runtime error: digest.hash_password: the system has no random bytes\n", stderr);
        exit(1);
    }
    return bytes_list(salt, SALT_SIZE, byte_ops);
}

/* RFC 7914, with 2 to the power of `cost` steps. The caller checks the settings, so a failure is missing memory. */
sigil_list *sigil_password_scrypt(const sigil_list *password, const sigil_list *salt, int32_t cost, int32_t block,
                                  int32_t lanes, const sigil_type_ops *byte_ops) {
    uint8_t key[KEY_SIZE];
    /* OpenSSL takes a missing password for none, and the data of an empty list can be NULL. */
    const char *text = password->length > 0 ? (const char *)password->data : "";
    if (EVP_PBE_scrypt(text, password->length, salt->data, salt->length, (uint64_t)1 << cost, (uint64_t)block,
                       (uint64_t)lanes, UINT64_MAX, key, KEY_SIZE) != 1) {
        sigil_abort_oom();
    }
    return bytes_list(key, KEY_SIZE, byte_ops);
}
