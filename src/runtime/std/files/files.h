#ifndef SIGIL_STD_FILES_H
#define SIGIL_STD_FILES_H

#include "../results.h"

#include <stdatomic.h>
#include <stdio.h>

/* The resource behind File and Buffer: an open C stream, or bytes in memory. */
typedef struct sigil_file sigil_file;

enum { FILE_READS = 1, FILE_WRITES = 2 };

/* Takes the stream; `name` is copied and appears in error messages. */
sigil_file *sigil_file_new(FILE *stream, const sigil_string *name, uint8_t access);

/* Put another stream between the file and the system: it takes over the stream that this returns, and has no position.
 * It reports wrong content with one of these errno values, which no file of the system gives. `failure` is its errno
 * value, or 0; with one, the layer writes nothing more. */
FILE *sigil_file_put_layer(sigil_file *file, FILE *layer, int *failure);
enum { SIGIL_FILE_NOT_GZIP = 1 << 20, SIGIL_FILE_DAMAGED, SIGIL_FILE_CUT };

/* Another descriptor of an open file, or -1 with errno: EBADF for a closed one. The two have one position, and `pread`
 * uses none. */
int sigil_file_share(const sigil_file *file);

/* The errors of std.files.io and std.files.fs. The message is `operation 'path': reason`. */
std_error sigil_file_path_error(cause why, const char *operation, const sigil_string *path, const char *reason);
std_error sigil_file_system_error(int error, const char *operation, const sigil_string *path);
std_error sigil_file_text_error(const char *operation, const sigil_string *path, uint64_t offset);
/* Let a write to a pipe that nobody reads any more return an error instead of ending the program. */
void sigil_file_expect_broken_pipe(int descriptor);

/* Work on an open descriptor, also from another thread: they touch no Sigil value. Both return an errno
 * value or 0, and ECANCELED soon after `stop`, when not NULL, becomes true. */
typedef struct {
    uint8_t *bytes; /* the caller frees it */
    size_t length;
} sigil_file_contents;
int sigil_file_read_rest(int descriptor, const atomic_bool *stop, sigil_file_contents *read_bytes);
/* A list[byte] that takes over the bytes, without a copy that would double the memory and hold the
 * thread for seconds on a large file. */
sigil_list *sigil_file_bytes_list(const sigil_type_ops *byte_ops, sigil_file_contents *contents);
/* As fs.write_bytes(path, data, atomic=true): `name` has the old content or all the new one. */
int sigil_file_replace(const char *name, const atomic_bool *stop, const uint8_t *bytes, size_t length);
int sigil_file_write_all(int descriptor, const atomic_bool *stop, const uint8_t *bytes, size_t length);

#endif
