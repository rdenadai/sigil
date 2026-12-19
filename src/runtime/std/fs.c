#define _DEFAULT_SOURCE
#include "../lists_internal.h"
#include "files.h"

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <sys/stat.h>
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

/* Let a write to a pipe that nobody reads any more return an error instead of ending the program. */
static void expect_broken_pipe(int descriptor) {
    struct stat details;
    struct sigaction action;
    if (fstat(descriptor, &details) != 0 || !S_ISFIFO(details.st_mode)) return;
    if (sigaction(SIGPIPE, NULL, &action) == 0 && action.sa_handler == SIG_DFL) signal(SIGPIPE, SIG_IGN);
}

static int write_contents(const sigil_string *path, int flags, const uint8_t *bytes, size_t length) {
    char *name = system_path(path);
    if (name == NULL) return EINVAL;
    int descriptor = open_retrying(name, O_WRONLY | O_CREAT | flags);
    int error = descriptor < 0 ? errno : 0;
    free(name);
    if (error != 0) return error;
    expect_broken_pipe(descriptor);
    while (length > 0) {
        ssize_t count = write(descriptor, bytes, length < 1 << 30 ? length : 1 << 30);
        if (count >= 0) {
            bytes += count;
            length -= (size_t)count;
        } else if (errno != EINTR) {
            error = errno;
            break;
        }
    }
    /* Some file systems report a full disk only here. After EINTR the descriptor is closed too. */
    if (close(descriptor) != 0 && error == 0 && errno != EINTR) error = errno;
    return error;
}

void sigil_fs_write_text(const sigil_string *path, const sigil_string *value, none_result *result) {
    int error = write_contents(path, O_TRUNC, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    finish(result, error, "write_text", path);
}

void sigil_fs_write_bytes(const sigil_string *path, const sigil_list *data, none_result *result) {
    finish(result, write_contents(path, O_TRUNC, data->data, (size_t)data->length), "write_bytes", path);
}

void sigil_fs_append_text(const sigil_string *path, const sigil_string *value, none_result *result) {
    int error = write_contents(path, O_APPEND, sigil_string_bytes(value), (size_t)sigil_string_byte_length(value));
    finish(result, error, "append_text", path);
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
    if (chosen->access & FILE_WRITES) expect_broken_pipe(descriptor);
    /* Report the position where an append will write. A pipe has none. */
    if (chosen->flags & O_APPEND) fseeko(stream, 0, SEEK_END);
    result->ok = 1;
    result->file = sigil_file_new(stream, path, chosen->access);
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

/* Directories */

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
