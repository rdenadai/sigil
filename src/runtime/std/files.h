#ifndef SIGIL_STD_FILES_H
#define SIGIL_STD_FILES_H

#include "results.h"

#include <stdio.h>

/* The resource behind File and Buffer: an open C stream, or bytes in memory. */
typedef struct sigil_file sigil_file;

enum { FILE_READS = 1, FILE_WRITES = 2 };

/* Takes the stream; `name` is copied and appears in error messages. */
sigil_file *sigil_file_new(FILE *stream, const sigil_string *name, uint8_t access);

/* The errors of std.io and std.fs. The message is `operation 'path': reason`. */
const char *sigil_file_error_code(int error);
std_error sigil_file_path_error(const char *code, const char *operation, const sigil_string *path, const char *reason);
std_error sigil_file_system_error(int error, const char *operation, const sigil_string *path);
std_error sigil_file_text_error(const char *operation, const sigil_string *path, uint64_t offset);
/* Let a write to a pipe that nobody reads any more return an error instead of ending the program. */
void sigil_file_expect_broken_pipe(int descriptor);

#endif
