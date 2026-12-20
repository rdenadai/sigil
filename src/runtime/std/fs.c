#define _DEFAULT_SOURCE
#include "../lists_internal.h"
#include "files.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

/* Natives of std.fs that act on whole files and on directories. They block the
 * calling thread. Each one fills `result`; the caller owns what it holds. */

/* Result[string, IoError] */
typedef struct {
    uint8_t ok;
    sigil_string *text;
    std_error error;
} text_result;

/* Result[list[byte], IoError] and Result[list[string], IoError] */
typedef struct {
    uint8_t ok;
    sigil_list *items;
    std_error error;
} list_result;

/* Result[FileInfo, IoError] */
typedef struct {
    uint8_t ok;
    struct {
        sigil_string *kind;
        int64_t size;
        int64_t modified_ms;
        int32_t mode;
    } info;
    std_error error;
} info_result;

static void finish(none_result *result, int error, const char *operation, const sigil_string *path) {
    *result = (none_result){.ok = error == 0};
    if (error != 0) result->error = sigil_file_system_error(error, operation, path);
}

/* A copy of the path for the system, or NULL when no file can have that name. The caller frees it. */
static char *system_path(const sigil_string *path) {
    size_t length = (size_t)sigil_string_byte_length(path);
    const uint8_t *bytes = sigil_string_bytes(path);
    if (length == 0 || memchr(bytes, '\0', length) != NULL) return NULL;
    char *name = allocate(length + 1);
    memcpy(name, bytes, length);
    return name;
}

static int open_retrying(const char *name, int flags) {
    int descriptor;
    do {
        descriptor = open(name, flags | O_CLOEXEC, 0666);
    } while (descriptor < 0 && errno == EINTR);
    return descriptor;
}

/* Reading */

typedef struct {
    uint8_t *bytes;
    size_t length;
} contents;

/* Read the whole file. Returns an errno value, or 0 with bytes that the caller frees. */
static int read_contents(const sigil_string *path, contents *read_bytes) {
    char *name = system_path(path);
    if (name == NULL) return EINVAL;
    int descriptor = open_retrying(name, O_RDONLY);
    int error = descriptor < 0 ? errno : 0;
    free(name);
    if (error != 0) return error;
    struct stat details;
    size_t capacity = 65536;
    /* One byte more than the size, so that the read that finds the end needs no growth. */
    if (fstat(descriptor, &details) == 0 && details.st_size > 0 && (uintmax_t)details.st_size < SIZE_MAX) {
        capacity = (size_t)details.st_size + 1;
    }
    uint8_t *bytes = malloc(capacity);
    if (bytes == NULL) sigil_abort_oom();
    size_t length = 0;
    for (;;) {
        if (length == capacity) {
            if (capacity > SIZE_MAX / 2) sigil_abort_oom();
            capacity *= 2;
            uint8_t *grown = realloc(bytes, capacity);
            if (grown == NULL) sigil_abort_oom();
            bytes = grown;
        }
        size_t room = capacity - length;
        /* macOS refuses a request over INT_MAX. */
        ssize_t count = read(descriptor, bytes + length, room < 1 << 30 ? room : 1 << 30);
        if (count == 0) break;
        if (count > 0) {
            length += (size_t)count;
        } else if (errno != EINTR) {
            error = errno;
            break;
        }
    }
    close(descriptor);
    if (error != 0) {
        free(bytes);
        return error;
    }
    *read_bytes = (contents){bytes, length};
    return 0;
}

void sigil_fs_read_text(const sigil_string *path, text_result *result) {
    *result = (text_result){0};
    contents file;
    int error = read_contents(path, &file);
    if (error != 0) {
        result->error = sigil_file_system_error(error, "read_text", path);
        return;
    }
    uint64_t bad_offset;
    result->text = sigil_string_from_utf8(file.bytes, file.length, &bad_offset);
    result->ok = result->text != NULL;
    if (!result->ok) result->error = sigil_file_text_error("read_text", path, bad_offset);
    free(file.bytes);
}

void sigil_fs_read_bytes(const sigil_string *path, const sigil_type_ops *byte_ops, list_result *result) {
    *result = (list_result){0};
    contents file;
    int error = read_contents(path, &file);
    if (error != 0) {
        result->error = sigil_file_system_error(error, "read_bytes", path);
        return;
    }
    result->ok = 1;
    result->items = sigil_list_new(byte_ops, file.bytes, file.length);
    if (result->items == NULL) sigil_abort_oom();
    free(file.bytes);
}

typedef struct {
    sigil_string **items;
    size_t count;
    size_t capacity;
} names;

static void add_name(names *found, sigil_string *name) {
    if (found->count == found->capacity) {
        found->capacity = found->capacity * 2 + 16;
        if (!sigil_allocation_fits(found->capacity, sizeof(*found->items))) sigil_abort_oom();
        sigil_string **grown = realloc(found->items, found->capacity * sizeof(*grown));
        if (grown == NULL) sigil_abort_oom();
        found->items = grown;
    }
    found->items[found->count++] = name;
}

/* Drop the names, after `items`, when not NULL, has taken them as a list. */
static void finish_names(names *found, const sigil_type_ops *string_ops, sigil_list **items) {
    if (items != NULL) {
        *items = sigil_list_new(string_ops, found->items, found->count);
        if (*items == NULL) sigil_abort_oom();
    }
    for (size_t index = 0; index < found->count; ++index) sigil_string_release(found->items[index]);
    free(found->items);
}

void sigil_fs_read_lines(const sigil_string *path, const sigil_type_ops *string_ops, list_result *result) {
    *result = (list_result){0};
    contents file;
    int error = read_contents(path, &file);
    if (error != 0) {
        result->error = sigil_file_system_error(error, "read_lines", path);
        return;
    }
    names lines = {0};
    size_t start = 0;
    result->ok = 1;
    while (start < file.length) {
        const uint8_t *line = file.bytes + start;
        const uint8_t *feed = memchr(line, '\n', file.length - start);
        size_t length = feed != NULL ? (size_t)(feed - line) : file.length - start;
        size_t next = start + length + 1;
        if (feed != NULL && length > 0 && line[length - 1] == '\r') --length;
        uint64_t bad_offset;
        sigil_string *decoded = sigil_string_from_utf8(line, length, &bad_offset);
        if (decoded == NULL) {
            result->ok = 0;
            result->error = sigil_file_text_error("read_lines", path, start + bad_offset);
            break;
        }
        add_name(&lines, decoded);
        start = next;
    }
    finish_names(&lines, string_ops, result->ok ? &result->items : NULL);
    free(file.bytes);
}

/* Writing */

static int write_bytes(int descriptor, const uint8_t *bytes, size_t length) {
    while (length > 0) {
        ssize_t count = write(descriptor, bytes, length < 1 << 30 ? length : 1 << 30);
        if (count >= 0) {
            bytes += count;
            length -= (size_t)count;
        } else if (errno != EINTR) {
            return errno;
        }
    }
    return 0;
}

static int sync_retrying(int descriptor) {
    int status;
    do {
        status = fsync(descriptor);
    } while (status != 0 && errno == EINTR);
    return status != 0 ? errno : 0;
}

/* Give the staged file the owner and permissions of the old one, after its content: writing clears
 * set-user-ID. Bits that would go to another user or group than the old file's are dropped. */
static int keep_access(int descriptor, const struct stat *old) {
    mode_t mode = old->st_mode & 07777;
    struct stat now;
    if (fstat(descriptor, &now) != 0) return errno;
    /* Only root can give a file away, but an owner may pick any group it belongs to. */
    if ((now.st_uid != old->st_uid || now.st_gid != old->st_gid) && fchown(descriptor, old->st_uid, old->st_gid) != 0) {
        if (now.st_uid != old->st_uid) mode &= ~(mode_t)S_ISUID;
        if (now.st_gid != old->st_gid && fchown(descriptor, (uid_t)-1, old->st_gid) != 0) {
            mode &= ~(mode_t)(S_ISGID | S_IRWXG);
        }
    }
    return fchmod(descriptor, mode) != 0 ? errno : 0;
}

/* Close after writing. Returns `error`, or else what the system says only now, such as a full disk. */
static int close_written(int descriptor, int error) {
    /* After EINTR the descriptor is closed too. */
    return close(descriptor) != 0 && error == 0 && errno != EINTR ? errno : error;
}

static int write_contents(const sigil_string *path, int flags, const uint8_t *bytes, size_t length) {
    char *name = system_path(path);
    if (name == NULL) return EINVAL;
    int descriptor = open_retrying(name, O_WRONLY | O_CREAT | flags);
    int error = descriptor < 0 ? errno : 0;
    free(name);
    if (error != 0) return error;
    sigil_file_expect_broken_pipe(descriptor);
    return close_written(descriptor, write_bytes(descriptor, bytes, length));
}

/* Create a file that did not exist in `directory`, which ends in a slash or is empty.
 * Returns its descriptor and its name, which the caller frees, or -1 with errno set. */
static int create_unique(const char *directory, size_t length, mode_t mode, char **name) {
    size_t size = length + 64;
    *name = allocate(size);
    for (unsigned int attempt = 0;; ++attempt) {
        struct timespec now;
        clock_gettime(CLOCK_REALTIME, &now);
        snprintf(*name, size, "%.*s.sigil-%lx-%lx-%x", (int)length, directory, (unsigned long)getpid(),
                 (unsigned long)now.tv_sec * 1000000000UL + (unsigned long)now.tv_nsec, attempt);
        int descriptor = open(*name, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, mode);
        if (descriptor >= 0) return descriptor;
        if (errno != EEXIST && errno != EINTR) {
            int error = errno;
            free(*name);
            *name = NULL;
            errno = error;
            return -1;
        }
    }
}

/* Write a new file beside `name` and give it that name in one step. */
static int replace_file(const char *name, const struct stat *old, const uint8_t *bytes, size_t length) {
    const char *slash = strrchr(name, '/');
    size_t directory = slash != NULL ? (size_t)(slash - name) + 1 : 0;
    char *staged;
    /* Until it has the permissions of the old file, nobody else may read it. */
    int descriptor = create_unique(name, directory, old != NULL ? 0600 : 0666, &staged);
    if (descriptor < 0) return errno;
    int error = write_bytes(descriptor, bytes, length);
    if (error == 0 && old != NULL) error = keep_access(descriptor, old);
    if (error == 0) error = sync_retrying(descriptor);
    error = close_written(descriptor, error);
    if (error == 0 && rename(staged, name) != 0) error = errno;
    if (error != 0) unlink(staged);
    free(staged);
    if (error != 0) return error;
    /* The new name is on the disk once the directory is. Not every file system can say so. */
    char *parent = directory > 0 ? strndup(name, directory) : strdup(".");
    if (parent == NULL) sigil_abort_oom();
    int opened = open_retrying(parent, O_RDONLY);
    free(parent);
    if (opened >= 0) {
        sync_retrying(opened);
        close(opened);
    }
    return 0;
}

static int replace_contents(const sigil_string *path, const uint8_t *bytes, size_t length) {
    char *name = system_path(path);
    if (name == NULL) return EINVAL;
    struct stat old;
    uint8_t exists = lstat(name, &old) == 0;
    int error = exists || errno == ENOENT ? 0 : errno;
    if (exists && S_ISLNK(old.st_mode)) {
        char *target = realpath(name, NULL);
        if (target == NULL || stat(target, &old) != 0) error = errno;
        free(name);
        name = target;
    }
    if (error == 0 && exists && !S_ISREG(old.st_mode)) error = S_ISDIR(old.st_mode) ? EISDIR : EINVAL;
    if (error == 0) error = replace_file(name, exists ? &old : NULL, bytes, length);
    free(name);
    return error;
}

void sigil_fs_write_text(const sigil_string *path, const sigil_string *value, none_result *result) {
    int error = write_contents(path, O_TRUNC, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    finish(result, error, "write_text", path);
}

void sigil_fs_write_bytes(const sigil_string *path, const sigil_list *data, none_result *result) {
    finish(result, write_contents(path, O_TRUNC, data->data, (size_t)data->length), "write_bytes", path);
}

void sigil_fs_replace_text(const sigil_string *path, const sigil_string *value, none_result *result) {
    int error = replace_contents(path, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    finish(result, error, "write_text", path);
}

void sigil_fs_replace_bytes(const sigil_string *path, const sigil_list *data, none_result *result) {
    finish(result, replace_contents(path, data->data, (size_t)data->length), "write_bytes", path);
}

void sigil_fs_append_text(const sigil_string *path, const sigil_string *value, none_result *result) {
    int error = write_contents(path, O_APPEND, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    finish(result, error, "append_text", path);
}

/* Copy one open file into another. The target is emptied only when it is certain to be another file.
 * `reading` says whether a failure came from the source. */
static int copy_contents(int source, int target, const struct stat *from, uint8_t *reading) {
    struct stat to;
    if (fstat(target, &to) != 0) return errno;
    if (from->st_dev == to.st_dev && from->st_ino == to.st_ino) return EINVAL;
    if (S_ISREG(to.st_mode)) {
        /* Empty it before it can get wider permissions. A target of another owner keeps its own. */
        if (ftruncate(target, 0) != 0) return errno;
        if (fchmod(target, from->st_mode & 0777) != 0 && errno != EPERM) return errno;
    }
    sigil_file_expect_broken_pipe(target);
    enum { CHUNK = 1 << 18 };
    uint8_t *bytes = allocate(CHUNK);
    int error = 0;
    while (error == 0) {
        ssize_t count = read(source, bytes, CHUNK);
        if (count == 0) break;
        if (count > 0) {
            error = write_bytes(target, bytes, (size_t)count);
        } else if (errno != EINTR) {
            error = errno;
            *reading = 1;
        }
    }
    free(bytes);
    return error;
}

void sigil_fs_copy(const sigil_string *source, const sigil_string *target, none_result *result) {
    char *from = system_path(source);
    char *to = system_path(target);
    struct stat details;
    int input = from != NULL && to != NULL ? open_retrying(from, O_RDONLY) : -1;
    int error = from == NULL || to == NULL ? EINVAL : input < 0 || fstat(input, &details) != 0 ? errno : 0;
    if (error == 0 && S_ISDIR(details.st_mode)) error = EISDIR;
    uint8_t reading = error != 0 && to != NULL;
    if (error == 0) {
        int output;
        do {
            output = open(to, O_WRONLY | O_CREAT | O_CLOEXEC, details.st_mode & 0777);
        } while (output < 0 && errno == EINTR);
        error = output < 0 ? errno : close_written(output, copy_contents(input, output, &details, &reading));
    }
    if (input >= 0) close(input);
    free(from);
    free(to);
    finish(result, error, "copy", reading || from == NULL ? source : target);
}

/* Open files */

/* Result[FileHandle, IoError] */
typedef struct {
    uint8_t ok;
    sigil_file *file;
    std_error error;
} file_result;

typedef struct {
    const char *operation;
    int flags;
    const char *mode; /* for fdopen */
    uint8_t access;
} opening;

/* fs.sl picks one by its index. */
static const opening openings[] = {
    {"open", O_RDONLY, "r", FILE_READS},
    {"create", O_WRONLY | O_CREAT | O_TRUNC, "w", FILE_WRITES},
    {"create_new", O_WRONLY | O_CREAT | O_EXCL, "w", FILE_WRITES},
    {"append", O_WRONLY | O_CREAT | O_APPEND, "a", FILE_WRITES},
    {"edit", O_RDWR, "r+", FILE_READS | FILE_WRITES},
};

void sigil_fs_open_file(const sigil_string *path, int32_t how, file_result *result) {
    *result = (file_result){0};
    const opening *chosen = &openings[how];
    char *name = system_path(path);
    int descriptor = name != NULL ? open_retrying(name, chosen->flags) : -1;
    int error = name == NULL ? EINVAL : descriptor < 0 ? errno : 0;
    free(name);
    struct stat details;
    FILE *stream = NULL;
    /* A directory opens for reading, but nothing can be read from it. */
    if (error == 0 && fstat(descriptor, &details) == 0 && S_ISDIR(details.st_mode)) error = EISDIR;
    if (error == 0 && (stream = fdopen(descriptor, chosen->mode)) == NULL) error = errno;
    if (error != 0) {
        if (descriptor >= 0) close(descriptor);
        result->error = sigil_file_system_error(error, chosen->operation, path);
        return;
    }
    if (chosen->access & FILE_WRITES) sigil_file_expect_broken_pipe(descriptor);
    /* Report the position where an append will write. A pipe has none. */
    if (chosen->flags & O_APPEND) fseeko(stream, 0, SEEK_END);
    result->ok = 1;
    result->file = sigil_file_new(stream, path, chosen->access);
}

/* The directory for temporary files, without the slashes at its end, or NULL with an error when its
 * name is not UTF-8. */
static sigil_string *temporary_root(const char *operation, std_error *error) {
    const char *root = getenv("TMPDIR");
    if (root == NULL || *root == '\0') root = "/tmp";
    size_t length = strlen(root);
    while (length > 1 && root[length - 1] == '/') --length;
    uint64_t bad_offset;
    sigil_string *name = sigil_string_from_utf8((const uint8_t *)root, length, &bad_offset);
    if (name == NULL) *error = sigil_file_path_error("invalid_data", operation, NULL, "TMPDIR is not valid UTF-8");
    return name;
}

void sigil_fs_open_temporary(file_result *result) {
    *result = (file_result){0};
    sigil_string *root = temporary_root("temp_file", &result->error);
    if (root == NULL) return;
    char *directory = system_path(root);
    size_t length = strlen(directory);
    directory[length] = '/';
    char *name;
    int descriptor = create_unique(directory, length + 1, 0600, &name);
    FILE *stream = NULL;
    int error = descriptor < 0 ? errno : 0;
    if (error == 0) {
        unlink(name);
        free(name);
        if ((stream = fdopen(descriptor, "r+")) == NULL) error = errno;
    }
    if (error != 0) {
        if (descriptor >= 0) close(descriptor);
        result->error = sigil_file_system_error(error, "temp_file", root);
    } else {
        sigil_string *label = text("<temporary file>");
        result->ok = 1;
        result->file = sigil_file_new(stream, label, FILE_READS | FILE_WRITES);
        sigil_string_release(label);
    }
    free(directory);
    sigil_string_release(root);
}

/* File information */

static void read_info(const sigil_string *path, int (*examine)(const char *, struct stat *), info_result *result) {
    *result = (info_result){0};
    char *name = system_path(path);
    struct stat details;
    int error = name == NULL ? EINVAL : examine(name, &details) != 0 ? errno : 0;
    free(name);
    if (error != 0) {
        result->error = sigil_file_system_error(error, "info", path);
        return;
    }
#ifdef __APPLE__
    struct timespec modified = details.st_mtimespec;
#else
    struct timespec modified = details.st_mtim;
#endif
    const char *kind = S_ISREG(details.st_mode) ? "file"
        : S_ISDIR(details.st_mode)              ? "directory"
        : S_ISLNK(details.st_mode)              ? "link"
                                                : "other";
    result->ok = 1;
    result->info.kind = text(kind);
    result->info.size = (int64_t)details.st_size;
    result->info.modified_ms = (int64_t)modified.tv_sec * 1000 + modified.tv_nsec / 1000000;
    result->info.mode = (int32_t)(details.st_mode & 07777);
}

void sigil_fs_stat_path(const sigil_string *path, info_result *result) {
    read_info(path, stat, result);
}

void sigil_fs_stat_link(const sigil_string *path, info_result *result) {
    read_info(path, lstat, result);
}

/* Take what the system wrote as a path, or say that it cannot be a Sigil string. */
static void finish_path(text_result *result, const char *value, const char *operation, const sigil_string *path) {
    uint64_t bad_offset;
    result->text = sigil_string_from_utf8((const uint8_t *)value, strlen(value), &bad_offset);
    result->ok = result->text != NULL;
    if (!result->ok) result->error = sigil_file_path_error("invalid_data", operation, path, "the path is not valid UTF-8");
}

void sigil_fs_make_link(const sigil_string *target, const sigil_string *path, none_result *result) {
    char *to = system_path(target);
    char *name = system_path(path);
    int error = to == NULL || name == NULL ? EINVAL : symlink(to, name) != 0 ? errno : 0;
    free(to);
    free(name);
    finish(result, error, "make_link", to == NULL ? target : path);
}

void sigil_fs_read_link(const sigil_string *path, text_result *result) {
    *result = (text_result){0};
    char *name = system_path(path);
    char target[PATH_MAX + 1];
    ssize_t length = name != NULL ? readlink(name, target, PATH_MAX) : -1;
    int error = name == NULL ? EINVAL : length < 0 ? errno : 0;
    free(name);
    if (error != 0) {
        result->error = sigil_file_system_error(error, "read_link", path);
        return;
    }
    target[length] = '\0';
    finish_path(result, target, "read_link", path);
}

void sigil_fs_set_mode(const sigil_string *path, int32_t mode, none_result *result) {
    char *name = system_path(path);
    uint8_t valid = name != NULL && mode >= 0 && mode <= 07777;
    int error = !valid ? EINVAL : chmod(name, (mode_t)mode) != 0 ? errno : 0;
    free(name);
    finish(result, error, "set_mode", path);
}

/* Directories */

void sigil_fs_current_dir(text_result *result) {
    *result = (text_result){0};
    char *name = getcwd(NULL, 0);
    int error = name == NULL ? errno : 0;
    sigil_string *here = text(".");
    if (error != 0) {
        result->error = sigil_file_system_error(error, "current_dir", here);
    } else {
        finish_path(result, name, "current_dir", here);
    }
    sigil_string_release(here);
    free(name);
}

void sigil_fs_temp_dir(text_result *result) {
    *result = (text_result){0};
    sigil_string *root = temporary_root("temp_dir", &result->error);
    if (root == NULL) return;
    char *directory = system_path(root);
    size_t size = strlen(directory) + sizeof("/sigil-XXXXXX");
    char *name = allocate(size);
    snprintf(name, size, "%s/sigil-XXXXXX", directory);
    if (mkdtemp(name) == NULL) {
        result->error = sigil_file_system_error(errno, "temp_dir", root);
    } else {
        finish_path(result, name, "temp_dir", root);
        if (!result->ok) rmdir(name);
    }
    free(name);
    free(directory);
    sigil_string_release(root);
}

static uint8_t is_dots(const char *name) {
    return strcmp(name, ".") == 0 || strcmp(name, "..") == 0;
}

static int compare_names(const void *left, const void *right) {
    const sigil_string *first = *(sigil_string *const *)left;
    const sigil_string *second = *(sigil_string *const *)right;
    uint64_t lengths[] = {sigil_string_byte_length(first), sigil_string_byte_length(second)};
    uint64_t shorter = lengths[0] < lengths[1] ? lengths[0] : lengths[1];
    int order = memcmp(sigil_string_bytes(first), sigil_string_bytes(second), (size_t)shorter);
    return order != 0 ? order : (lengths[0] > lengths[1]) - (lengths[0] < lengths[1]);
}

void sigil_fs_list_dir(const sigil_string *path, const sigil_type_ops *string_ops, list_result *result) {
    *result = (list_result){0};
    char *name = system_path(path);
    DIR *directory = name != NULL ? opendir(name) : NULL;
    int error = name == NULL ? EINVAL : directory == NULL ? errno : 0;
    free(name);
    names found = {0};
    uint8_t valid = 1;
    while (error == 0 && valid) {
        errno = 0;
        struct dirent *entry = readdir(directory);
        if (entry == NULL) {
            error = errno;
            break;
        }
        if (is_dots(entry->d_name)) continue;
        uint64_t bad_offset;
        sigil_string *decoded =
            sigil_string_from_utf8((const uint8_t *)entry->d_name, strlen(entry->d_name), &bad_offset);
        valid = decoded != NULL;
        if (valid) add_name(&found, decoded);
    }
    if (directory != NULL) closedir(directory);
    if (error != 0) {
        result->error = sigil_file_system_error(error, "list_dir", path);
    } else if (!valid) {
        result->error = sigil_file_path_error("invalid_data", "list_dir", path, "a name in the directory is not valid UTF-8");
    } else {
        result->ok = 1;
        if (found.count > 1) qsort(found.items, found.count, sizeof(*found.items), compare_names);
    }
    finish_names(&found, string_ops, result->ok ? &result->items : NULL);
}

void sigil_fs_make_one_dir(const sigil_string *path, none_result *result) {
    char *name = system_path(path);
    int error = name == NULL ? EINVAL : mkdir(name, 0777) != 0 ? errno : 0;
    free(name);
    finish(result, error, "make_dir", path);
}

/* Success when the directory exists already, also when another process has just made it. */
static int ensure_dir(const char *name) {
    if (mkdir(name, 0777) == 0) return 0;
    int error = errno;
    struct stat details;
    return stat(name, &details) == 0 && S_ISDIR(details.st_mode) ? 0 : error;
}

void sigil_fs_make_all_dirs(const sigil_string *path, none_result *result) {
    char *name = system_path(path);
    int error = name == NULL ? EINVAL : 0;
    for (char *end = name; error == 0 && *end != '\0';) {
        end += strspn(end, "/");
        end += strcspn(end, "/");
        char separator = *end;
        *end = '\0';
        error = ensure_dir(name);
        *end = separator;
        /* A file in the middle of the path, as the system says it for one directory. */
        if (error == EEXIST && end[strspn(end, "/")] != '\0') error = ENOTDIR;
    }
    free(name);
    finish(result, error, "make_dir", path);
}

void sigil_fs_remove(const sigil_string *path, none_result *result) {
    char *name = system_path(path);
    int error = name == NULL ? EINVAL : unlink(name) != 0 ? errno : 0;
    struct stat details;
    /* macOS says EPERM for a directory. */
    if (error == EPERM && lstat(name, &details) == 0 && S_ISDIR(details.st_mode)) error = EISDIR;
    free(name);
    finish(result, error, "remove", path);
}

void sigil_fs_remove_empty_dir(const sigil_string *path, none_result *result) {
    char *name = system_path(path);
    int error = name == NULL ? EINVAL : rmdir(name) != 0 ? errno : 0;
    free(name);
    /* POSIX also allows EEXIST for a directory with entries. */
    finish(result, error == EEXIST ? ENOTEMPTY : error, "remove_dir", path);
}

static int remove_entries(int descriptor);

/* Open a directory below `parent`, but never through a link. */
static int open_dir(int parent, const char *name) {
    int descriptor;
    do {
        descriptor = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    } while (descriptor < 0 && errno == EINTR);
    return descriptor;
}

static int remove_entry(int parent, const char *name) {
    int descriptor = open_dir(parent, name);
    if (descriptor >= 0) {
        int error = remove_entries(descriptor);
        if (error != 0) return error;
        return unlinkat(parent, name, AT_REMOVEDIR) == 0 || errno == ENOENT ? 0 : errno;
    }
    if (errno == ENOENT) return 0;
    /* An empty directory can go even when it cannot be read. */
    if (errno == EACCES) return unlinkat(parent, name, AT_REMOVEDIR) == 0 ? 0 : EACCES;
    if (errno != ENOTDIR && errno != ELOOP) return errno;
    return unlinkat(parent, name, 0) == 0 || errno == ENOENT ? 0 : errno;
}

/* Empty the directory and close `descriptor`. Returns an errno value or 0. */
static int remove_entries(int descriptor) {
    DIR *directory = fdopendir(descriptor);
    if (directory == NULL) {
        int error = errno;
        close(descriptor);
        return error;
    }
    int error = 0;
    /* Removing entries while reading can hide others, so read again until none is left. */
    for (uint8_t removed = 1; removed && error == 0;) {
        removed = 0;
        rewinddir(directory);
        while (error == 0) {
            errno = 0;
            struct dirent *entry = readdir(directory);
            if (entry == NULL) {
                error = errno;
                break;
            }
            if (is_dots(entry->d_name)) continue;
            error = remove_entry(descriptor, entry->d_name);
            removed = 1;
        }
    }
    closedir(directory);
    return error;
}

static int remove_tree(char *name) {
    /* With a slash at the end, the system would follow a link. */
    size_t length = strlen(name);
    while (length > 1 && name[length - 1] == '/') name[--length] = '\0';
    const char *slash = strrchr(name, '/');
    if (is_dots(slash != NULL ? slash + 1 : name)) return EINVAL;
    int descriptor = open_dir(AT_FDCWD, name);
    if (descriptor < 0) return errno == ELOOP ? ENOTDIR : errno;
    struct stat target;
    struct stat root;
    int error = fstat(descriptor, &target) != 0 || stat("/", &root) != 0 ? errno : 0;
    if (error == 0 && target.st_dev == root.st_dev && target.st_ino == root.st_ino) error = EINVAL;
    if (error != 0) {
        close(descriptor);
        return error;
    }
    error = remove_entries(descriptor);
    if (error != 0) return error;
    return rmdir(name) == 0 ? 0 : errno;
}

void sigil_fs_remove_tree(const sigil_string *path, none_result *result) {
    char *name = system_path(path);
    int error = name == NULL ? EINVAL : remove_tree(name);
    free(name);
    finish(result, error, "remove_dir", path);
}

void sigil_fs_rename(const sigil_string *source, const sigil_string *target, none_result *result) {
    char *from = system_path(source);
    char *to = system_path(target);
    int error = from == NULL || to == NULL ? EINVAL : rename(from, to) != 0 ? errno : 0;
    *result = (none_result){.ok = error == 0};
    if (from == NULL) {
        result->error = sigil_file_system_error(error, "rename", source);
    } else if (error != 0) {
        size_t size = strlen(from) + sizeof("rename '' to");
        char *operation = allocate(size);
        snprintf(operation, size, "rename '%s' to", from);
        result->error = sigil_file_system_error(error == EEXIST ? ENOTEMPTY : error, operation, target);
        free(operation);
    }
    free(from);
    free(to);
}
