#include "../../lists_internal.h"
#include "files.h"
#include "gzip.h"

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <string.h>
#include <unistd.h>

/* std.files.archive: the content of one entry as a File, and the same content on its way into a ZIP. The modules in
 * src/std/files/archive read and write everything else. */

/* The cryptography of OpenSSL, loaded with the first password, so that a program without one does not need it. */

typedef struct {
    int (*derive)(const char *password, int length, const uint8_t *salt, int salt_length, int rounds, int key_length,
                  uint8_t *key);
    void *(*new_cipher)(void);
    void (*free_cipher)(void *cipher);
    int (*start_cipher)(void *cipher, const void *kind, void *engine, const uint8_t *key, const uint8_t *iv);
    int (*run_cipher)(void *cipher, uint8_t *output, int *written, const uint8_t *input, int length);
    const void *(*ciphers[3])(void);
    void *(*new_digest)(void);
    void (*free_digest)(void *digest);
    int (*start_digest)(void *digest, const void *kind, void *engine);
    int (*run_digest)(void *digest, const void *input, size_t length);
    int (*finish_digest)(void *digest, uint8_t *output, unsigned int *length);
    const void *(*sha1)(void);
} library;

static const char *const library_names[] = {
#ifdef __APPLE__
    /* The system stops a program that loads its own libcrypto. */
    "libcrypto.3.dylib",
    "/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib",
    "/usr/local/opt/openssl@3/lib/libcrypto.3.dylib",
#else
    "libcrypto.so.3",
    "libcrypto.so.1.1",
#endif
};

static const library *crypto(void) {
    static library loaded;
    static _Atomic int state; /* 1 while a thread loads it, and 2 when it is there */
    if (atomic_load(&state) == 2) return &loaded;
    void *handle = NULL;
    for (size_t index = 0; handle == NULL && index < sizeof(library_names) / sizeof(*library_names); ++index) {
        handle = dlopen(library_names[index], RTLD_NOW | RTLD_LOCAL);
    }
    if (handle == NULL) return NULL;
    library found;
    const struct {
        const char *name;
        void *place;
    } wanted[] = {
        {"PKCS5_PBKDF2_HMAC_SHA1", &found.derive},
        {"EVP_CIPHER_CTX_new", &found.new_cipher},
        {"EVP_CIPHER_CTX_free", &found.free_cipher},
        {"EVP_EncryptInit_ex", &found.start_cipher},
        {"EVP_EncryptUpdate", &found.run_cipher},
        {"EVP_aes_128_ecb", &found.ciphers[0]},
        {"EVP_aes_192_ecb", &found.ciphers[1]},
        {"EVP_aes_256_ecb", &found.ciphers[2]},
        {"EVP_MD_CTX_new", &found.new_digest},
        {"EVP_MD_CTX_free", &found.free_digest},
        {"EVP_DigestInit_ex", &found.start_digest},
        {"EVP_DigestUpdate", &found.run_digest},
        {"EVP_DigestFinal_ex", &found.finish_digest},
        {"EVP_sha1", &found.sha1},
    };
    for (size_t index = 0; index < sizeof(wanted) / sizeof(*wanted); ++index) {
        void *symbol = dlsym(handle, wanted[index].name);
        if (symbol == NULL) {
            dlclose(handle);
            return NULL;
        }
        memcpy(wanted[index].place, &symbol, sizeof(symbol));
    }
    int nobody = 0;
    if (atomic_compare_exchange_strong(&state, &nobody, 1)) {
        loaded = found;
        atomic_store(&state, 2);
    } else {
        dlclose(handle);
        while (atomic_load(&state) != 2) usleep(1);
    }
    return &loaded;
}

/* The key of an entry: AES as WinZip has it, or the old method of ZIP. */

enum { AES_BLOCK = 16, SHA1_BLOCK = 64, SHA1_SIZE = 20, AES_CHECK = 2, AES_TAG = 10, OLD_HEADER = 12 };
/* 1 to 3 are the numbers of AES-128, AES-192, and AES-256 in the file. */
enum { LOCK_NONE = 0, LOCK_AES_LAST = 3, LOCK_OLD = 4 };

typedef struct {
    int kind;
    void *cipher;
    void *digest;
    uint8_t outer[SHA1_BLOCK];
    uint64_t block;                  /* the number of the next block of the key stream */
    uint8_t pad[AES_BLOCK * 256];    /* some of the key stream */
    size_t used;                     /* how much of it has been taken */
    uint32_t old[3];
} lock;

static size_t salt_size(int kind) {
    return (size_t)(4 + 4 * kind);
}

static void drop_lock(lock *dropped) {
    if (dropped->cipher != NULL) crypto()->free_cipher(dropped->cipher);
    if (dropped->digest != NULL) crypto()->free_digest(dropped->digest);
    memset(dropped, 0, sizeof(*dropped));
}

/* Get ready for AES, and write the two bytes that tell a wrong password. */
static void begin_aes(lock *made, int kind, const sigil_string *password, const uint8_t *salt, uint8_t *check) {
    const library *open_ssl = crypto();
    size_t size = (size_t)(8 + 8 * kind);
    uint8_t key[2 * 32 + AES_CHECK];
    *made = (lock){.kind = kind, .block = 1, .used = sizeof(made->pad)};
    if (sigil_string_byte_length(password) > INT_MAX) sigil_abort_oom();
    int ok = open_ssl->derive((const char *)sigil_string_bytes(password), (int)sigil_string_byte_length(password), salt,
                              (int)salt_size(kind), 1000, (int)(2 * size + AES_CHECK), key);
    made->cipher = open_ssl->new_cipher();
    made->digest = open_ssl->new_digest();
    if (made->cipher == NULL || made->digest == NULL) sigil_abort_oom();
    uint8_t inner[SHA1_BLOCK];
    for (size_t index = 0; index < SHA1_BLOCK; ++index) {
        uint8_t part = index < size ? key[size + index] : 0;
        inner[index] = part ^ 0x36;
        made->outer[index] = part ^ 0x5c;
    }
    ok = ok && open_ssl->start_cipher(made->cipher, open_ssl->ciphers[kind - 1](), NULL, key, NULL) &&
         open_ssl->start_digest(made->digest, open_ssl->sha1(), NULL) &&
         open_ssl->run_digest(made->digest, inner, SHA1_BLOCK);
    if (!ok) abort();
    memcpy(check, key + 2 * size, AES_CHECK);
    memset(key, 0, sizeof(key));
}

static void sign(lock *used, const uint8_t *bytes, size_t count) {
    if (!crypto()->run_digest(used->digest, bytes, count)) abort();
}

static void finish_aes(lock *used, uint8_t tag[SHA1_SIZE]) {
    const library *open_ssl = crypto();
    if (!open_ssl->finish_digest(used->digest, tag, NULL) ||
        !open_ssl->start_digest(used->digest, open_ssl->sha1(), NULL)) {
        abort();
    }
    sign(used, used->outer, SHA1_BLOCK);
    sign(used, tag, SHA1_SIZE);
    if (!open_ssl->finish_digest(used->digest, tag, NULL)) abort();
}

/* The same steps hide and show the bytes. The counter is little-endian, unlike the one of OpenSSL. */
static void run_aes(lock *used, uint8_t *bytes, size_t count) {
    for (size_t index = 0; index < count; ++index) {
        if (used->used == sizeof(used->pad)) {
            uint8_t counters[sizeof(used->pad)] = {0};
            for (size_t at = 0; at < sizeof(counters); at += AES_BLOCK, ++used->block) {
                for (int byte = 0; byte < 8; ++byte) counters[at + (size_t)byte] = (uint8_t)(used->block >> (8 * byte));
            }
            int written;
            if (!crypto()->run_cipher(used->cipher, used->pad, &written, counters, (int)sizeof(counters))) abort();
            used->used = 0;
        }
        bytes[index] ^= used->pad[used->used++];
    }
}

static uint32_t step_crc(uint32_t crc, uint8_t byte) {
    return (uint32_t)get_crc_table()[(crc ^ byte) & 0xff] ^ (crc >> 8);
}

static void step_old(lock *used, uint8_t plain) {
    used->old[0] = step_crc(used->old[0], plain);
    used->old[1] = (used->old[1] + (used->old[0] & 0xff)) * 134775813 + 1;
    used->old[2] = step_crc(used->old[2], (uint8_t)(used->old[1] >> 24));
}

static void show_old(lock *used, uint8_t *bytes, size_t count) {
    for (size_t index = 0; index < count; ++index) {
        uint32_t mixed = (used->old[2] | 2) & 0xffff;
        bytes[index] ^= (uint8_t)((mixed * (mixed ^ 1)) >> 8);
        step_old(used, bytes[index]);
    }
}

/* Reading */

/* How the bytes are packed; src/std/files/archive/shared.sl has the same numbers. */
enum { FORM_PLAIN, FORM_DEFLATE, FORM_GZIP };

/* The end of a part of a TAR is checked by nobody, and the one of an entry with AES by its tag. */
enum { CHECK_NOTHING = -1, CHECK_END = -2 };

typedef struct {
    sigil_layer functions;
    int descriptor;
    int64_t at; /* the packed bytes that nobody has read yet: from here to `end` */
    int64_t end;
    int form;
    lock lock;
    sigil_gzip_stream stream; /* its input is the input of a plain entry too */
    int64_t skip;             /* how many bytes come before the content */
    int64_t left;             /* how many bytes of the content are missing, or -1 for all that there is */
    int64_t wanted_crc;       /* or one of the two below */
    uint32_t crc;
    uint8_t ended;
    uint8_t tagged; /* the tag of AES has not been read */
    int failure; /* errno value of what ended it */
    uint8_t bytes[GZIP_STEP];
} part;

/* Returns an errno value or 0. */
static int read_at(int descriptor, uint8_t *bytes, size_t count, int64_t at) {
    while (count > 0) {
        ssize_t found = pread(descriptor, bytes, count, (off_t)at);
        if (found < 0 && errno == EINTR) continue;
        if (found < 0) return errno;
        if (found == 0) return SIGIL_FILE_CUT;
        bytes += found;
        at += found;
        count -= (size_t)found;
    }
    return 0;
}

static int refill(part *used) {
    size_t count = used->end - used->at < GZIP_STEP ? (size_t)(used->end - used->at) : GZIP_STEP;
    int error = read_at(used->descriptor, used->bytes, count, used->at);
    if (error != 0) return error;
    used->at += (int64_t)count;
    if (used->lock.kind == LOCK_OLD) {
        show_old(&used->lock, used->bytes, count);
    } else if (used->lock.kind != LOCK_NONE) {
        sign(&used->lock, used->bytes, count);
        run_aes(&used->lock, used->bytes, count);
        if (used->at == used->end) {
            used->tagged = 0;
            uint8_t tag[SHA1_SIZE];
            uint8_t written[AES_TAG];
            finish_aes(&used->lock, tag);
            error = read_at(used->descriptor, written, AES_TAG, used->end);
            if (error == 0 && memcmp(tag, written, AES_TAG) != 0) error = SIGIL_FILE_DAMAGED;
        }
    }
    used->stream.zlib.next_in = used->bytes;
    used->stream.zlib.avail_in = (uInt)count;
    return error;
}

/* Unpack at least one byte into the output of zlib, or set `ended`. Returns an errno value or 0. */
static int unpack(part *used) {
    z_stream *zlib = &used->stream.zlib;
    uInt before = zlib->avail_out;
    while (zlib->avail_out == before && !used->ended) {
        if (zlib->avail_in == 0 && (used->at < used->end || used->tagged)) {
            int error = refill(used);
            if (error != 0) return error;
        }
        uint8_t last = used->at == used->end;
        if (used->form == FORM_PLAIN) {
            uInt count = zlib->avail_in < zlib->avail_out ? zlib->avail_in : zlib->avail_out;
            if (count > 0) memcpy(zlib->next_out, zlib->next_in, count);
            zlib->next_in += count, zlib->avail_in -= count;
            zlib->next_out += count, zlib->avail_out -= count;
            used->ended = count == 0;
        } else if (used->form == FORM_DEFLATE) {
            int status = inflate(zlib, Z_NO_FLUSH);
            if (status == Z_MEM_ERROR) sigil_abort_oom();
            if (status == Z_STREAM_END) {
                /* Nothing can follow it. */
                if (zlib->avail_in > 0 || !last) return SIGIL_FILE_DAMAGED;
                used->ended = 1;
            } else if (status != Z_OK && status != Z_BUF_ERROR) {
                return SIGIL_FILE_DAMAGED;
            } else if (zlib->avail_in == 0 && last && zlib->avail_out == before) {
                return SIGIL_FILE_CUT;
            }
        } else {
            sigil_gzip_inflate(&used->stream);
            if (used->stream.problem != NO_PROBLEM) return SIGIL_FILE_DAMAGED;
            if (zlib->avail_in == 0 && last && zlib->avail_out == before) {
                if (used->stream.inside || !used->stream.began) return SIGIL_FILE_CUT;
                used->ended = 1;
            }
        }
    }
    return 0;
}

/* After the last byte of an entry of a ZIP: nothing more may come out, and the checksum has to match. */
static int check_end(part *used) {
    uint8_t more;
    used->stream.zlib.next_out = &more;
    used->stream.zlib.avail_out = 1;
    int error = unpack(used);
    if (error != 0) return error;
    uint8_t right = used->wanted_crc == CHECK_END || used->crc == (uint32_t)used->wanted_crc;
    return used->ended && right ? 0 : SIGIL_FILE_DAMAGED;
}

static int fill(part *used, uint8_t *bytes, size_t count, size_t *found) {
    z_stream *zlib = &used->stream.zlib;
    uint8_t *start = bytes;
    while (used->left != 0 && !used->ended && *found == 0) {
        uint8_t dropped[4096];
        uint8_t skips = used->skip > 0;
        int64_t most = skips ? used->skip : used->left < 0 ? INT_MAX : used->left;
        size_t room = skips ? sizeof(dropped) : count;
        zlib->next_out = skips ? dropped : start;
        zlib->avail_out = most < (int64_t)room ? (uInt)most : room < INT_MAX ? (uInt)room : INT_MAX;
        uInt before = zlib->avail_out;
        int error = unpack(used);
        if (error != 0) return error;
        size_t made = before - zlib->avail_out;
        if (skips) {
            used->skip -= (int64_t)made;
        } else {
            if (used->left > 0) used->left -= (int64_t)made;
            used->crc = (uint32_t)crc32(used->crc, start, (uInt)made);
            *found = made;
        }
        if (used->ended && (used->left > 0 || used->skip > 0)) return SIGIL_FILE_CUT;
    }
    /* Before the last bytes go out: a program that knows the size does not read on. */
    if (used->left == 0 && used->wanted_crc != CHECK_NOTHING) {
        int error = check_end(used);
        used->wanted_crc = CHECK_NOTHING;
        return error;
    }
    return 0;
}

static ssize_t read_part(void *layer, char *bytes, size_t count) {
    part *used = layer;
    size_t found = 0;
    if (used->failure == 0) used->failure = fill(used, (uint8_t *)bytes, count, &found);
    if (used->failure == 0) return (ssize_t)found;
    errno = used->failure;
    return -1;
}

static int close_part(void *layer) {
    part *used = layer;
    sigil_gzip_end(&used->stream);
    drop_lock(&used->lock);
    if (used->descriptor >= 0) close(used->descriptor);
    free(used);
    return 0;
}

/* Move past the bytes that check the password. Returns EACCES for a wrong one, another errno value, or 0. */
static int unlock(part *used, int kind, const sigil_string *password, uint8_t check) {
    uint8_t bytes[OLD_HEADER > 16 + AES_CHECK ? OLD_HEADER : 16 + AES_CHECK];
    if (kind == LOCK_OLD) {
        if (used->end - used->at < OLD_HEADER) return SIGIL_FILE_DAMAGED;
        int error = read_at(used->descriptor, bytes, OLD_HEADER, used->at);
        if (error != 0) return error;
        used->lock = (lock){.kind = LOCK_OLD, .old = {0x12345678, 0x23456789, 0x34567890}};
        const uint8_t *letters = sigil_string_bytes(password);
        for (int64_t index = 0; index < (int64_t)sigil_string_byte_length(password); ++index) step_old(&used->lock, letters[index]);
        show_old(&used->lock, bytes, OLD_HEADER);
        used->at += OLD_HEADER;
        return bytes[OLD_HEADER - 1] == check ? 0 : EACCES;
    }
    size_t salt = salt_size(kind);
    if (used->end - used->at < (int64_t)salt + AES_CHECK + AES_TAG) return SIGIL_FILE_DAMAGED;
    int error = read_at(used->descriptor, bytes, salt + AES_CHECK, used->at);
    if (error != 0) return error;
    if (crypto() == NULL) return ENOSYS;
    uint8_t expected[AES_CHECK];
    begin_aes(&used->lock, kind, password, bytes, expected);
    used->at += (int64_t)salt + AES_CHECK;
    used->end -= AES_TAG;
    used->tagged = 1;
    return memcmp(expected, bytes + salt, AES_CHECK) == 0 ? 0 : EACCES;
}

static const char NO_LIBRARY[] =
    "a password needs OpenSSL 3: install libssl3 (Debian, Ubuntu), openssl-libs (Fedora) or openssl (Homebrew, Arch)";

/* Result[FileHandle, IoError] */
typedef struct {
    uint8_t ok;
    sigil_file *file;
    std_error error;
} file_result;

/* A File with a part of the bytes of another one, which stay `stored` bytes from `start`. `name` is for the messages.
 * A size of -1 is all that there is; `crc` can be CHECK_NOTHING or CHECK_END. */
void sigil_archive_open_part(const sigil_file *whole, const sigil_string *name, int64_t start, int64_t stored,
                             int32_t form, int64_t skip, int64_t size, int64_t crc, int32_t lock_kind,
                             const sigil_string *password, uint8_t check, file_result *result) {
    *result = (file_result){0};
    part *made = allocate(sizeof(*made));
    made->functions = (sigil_layer){.reads = read_part, .closes = close_part};
    made->at = start;
    made->end = start + stored;
    made->form = form;
    made->skip = skip;
    made->left = size;
    made->wanted_crc = crc;
    made->stream.level = LEVEL_NONE;
    made->stream.problem = NO_PROBLEM;
    made->descriptor = sigil_file_share(whole);
    int error = made->descriptor < 0 ? errno : 0;
    if (error == 0 && lock_kind != LOCK_NONE) error = unlock(made, lock_kind, password, check);
    if (error == 0) {
        if (form != FORM_PLAIN) {
            sigil_gzip_begin(&made->stream, LEVEL_READS, form == FORM_GZIP ? WINDOW_GZIP : WINDOW_RAW);
        }
        FILE *opened = sigil_layer_open(&made->functions);
        result->ok = 1;
        result->file = sigil_file_new(opened, name, FILE_READS);
        sigil_file_put_layer(result->file, opened, &made->failure);
        return;
    }
    close_part(made);
    result->error = error == ENOSYS
                        ? sigil_file_path_error(because(IO_INVALID_ARGUMENT), "open", name, NO_LIBRARY)
                        : sigil_file_system_error(error, "open", name);
}

uint8_t sigil_archive_can_lock(void) {
    return crypto() != NULL;
}

/* Writing: the content of an entry of a ZIP, compressed and hidden. */

typedef struct sigil_archive_packer {
    uint64_t refcount;
    sigil_gzip_stream stream;
    lock lock;
    uint32_t crc;
    uint8_t salt[16];
    uint8_t check[AES_CHECK];
    uint8_t began;
} packer;

/* Level 0 only stores. Without a password there is no salt. */
packer *sigil_archive_packer_new(int32_t level, const sigil_string *password, const sigil_list *salt) {
    packer *made = allocate(sizeof(*made));
    made->refcount = 1;
    made->stream.level = LEVEL_NONE;
    if (level > 0) sigil_gzip_begin(&made->stream, level, WINDOW_RAW);
    if (salt->length == sizeof(made->salt)) {
        memcpy(made->salt, salt->data, sizeof(made->salt));
        begin_aes(&made->lock, LOCK_AES_LAST, password, made->salt, made->check);
    }
    return made;
}

void sigil_archive_packer_retain(packer *kept) {
    if (kept != NULL) kept->refcount++;
}

void sigil_archive_packer_release(packer *dropped) {
    if (dropped == NULL || --dropped->refcount != 0) return;
    sigil_gzip_end(&dropped->stream);
    drop_lock(&dropped->lock);
    free(dropped);
}

int64_t sigil_archive_packer_crc(const packer *used) {
    return used->crc;
}

static uint8_t *room_for(sigil_file_contents *found, size_t *capacity, size_t count) {
    if (*capacity - found->length < count) {
        if (*capacity > SIZE_MAX / 4 || count > SIZE_MAX / 4) sigil_abort_oom();
        *capacity = *capacity * 2 + count;
        uint8_t *grown = realloc(found->bytes, *capacity);
        if (grown == NULL) sigil_abort_oom();
        found->bytes = grown;
    }
    return found->bytes + found->length;
}

static void put(sigil_file_contents *found, size_t *capacity, const uint8_t *bytes, size_t count) {
    if (count == 0) return;
    memcpy(room_for(found, capacity, count), bytes, count);
    found->length += count;
}

/* What the archive holds for these bytes; the ones with `last` end the entry. Takes less than 4 GB at a time. */
sigil_list *sigil_archive_pack(packer *used, const sigil_list *data, uint8_t last, const sigil_type_ops *byte_ops) {
    sigil_file_contents found = {0};
    size_t capacity = 0;
    uint8_t locks = used->lock.kind != LOCK_NONE;
    if (locks && !used->began) {
        put(&found, &capacity, used->salt, sizeof(used->salt));
        put(&found, &capacity, used->check, AES_CHECK);
    }
    used->began = 1;
    size_t start = found.length;
    if (data->length > UINT_MAX) sigil_abort_oom();
    if (data->length > 0) used->crc = (uint32_t)crc32(used->crc, data->data, (uInt)data->length);
    if (used->stream.level == LEVEL_NONE) {
        put(&found, &capacity, data->data, (size_t)data->length);
    } else {
        z_stream *zlib = &used->stream.zlib;
        zlib->next_in = data->data;
        zlib->avail_in = (uInt)data->length;
        do {
            zlib->next_out = room_for(&found, &capacity, GZIP_STEP);
            zlib->avail_out = GZIP_STEP;
            deflate(zlib, last & 1 ? Z_FINISH : Z_NO_FLUSH);
            found.length += GZIP_STEP - zlib->avail_out;
        } while (zlib->avail_out == 0);
        zlib->next_in = NULL; /* the list can go away */
    }
    if (locks) {
        run_aes(&used->lock, found.bytes + start, found.length - start);
        sign(&used->lock, found.bytes + start, found.length - start);
        if (last & 1) {
            uint8_t tag[SHA1_SIZE];
            finish_aes(&used->lock, tag);
            put(&found, &capacity, tag, AES_TAG);
        }
    }
    if (found.length != 0 && found.length <= capacity / 2) {
        uint8_t *packed = realloc(found.bytes, found.length);
        if (packed != NULL) found.bytes = packed;
    }
    return sigil_file_bytes_list(byte_ops, &found);
}
