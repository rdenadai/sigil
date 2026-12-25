#ifndef SIGIL_STD_GZIP_H
#define SIGIL_STD_GZIP_H

#include <stdint.h>
#include <stdio.h>
#include <sys/types.h>

#ifdef __has_include
#if !__has_include(<zlib.h>)
#error "std.files.gzip and std.files.archive need the zlib library: install zlib1g-dev (Debian, Ubuntu), zlib-devel (Fedora) or zlib (Homebrew, Arch)"
#endif
#endif
#include <zlib.h>

/* What std.files.gzip and std.files.archive share: a stream of zlib, and a C stream with functions of our own. */

/* In the order of the variants of GzipReason. */
enum { GZIP_DAMAGED, GZIP_INCOMPLETE, GZIP_TOO_LARGE, NO_PROBLEM = -1 };
/* Levels from 0 to 9 compress. */
enum { LEVEL_READS = -1, LEVEL_NONE = -2 };
/* What the window of zlib says about the format: 16 more asks for the header and the checksum of gzip, and a negative
 * one for data without any. */
enum { WINDOW_GZIP = 15 + 16, WINDOW_RAW = -15 };
enum { GZIP_STEP = 65536 };

typedef struct sigil_gzip_stream {
    uint64_t refcount;
    z_stream zlib;
    int level;      /* LEVEL_NONE before the first data: the state of zlib is large */
    uint8_t inside; /* a part has begun and has not ended; several of them are one text */
    uint8_t began;  /* there was a part */
    int problem;    /* it stays: nothing after damaged data makes sense */
    uint64_t left;  /* how many bytes may still come out */
} sigil_gzip_stream;

void sigil_gzip_begin(sigil_gzip_stream *made, int level, int window);
void sigil_gzip_end(sigil_gzip_stream *closed);
/* Unpack until the input is used up, the output is full, or the data is wrong. */
void sigil_gzip_inflate(sigil_gzip_stream *used);

/* The first member of what a C stream of our own works on. A stream reads or writes, so one of the two is NULL. */
typedef struct {
    ssize_t (*reads)(void *layer, char *bytes, size_t count);        /* -1 with errno for a failure */
    ssize_t (*writes)(void *layer, const char *bytes, size_t count); /* 0 with errno for a failure */
    int (*closes)(void *layer);
} sigil_layer;
FILE *sigil_layer_open(sigil_layer *layer);

#endif
