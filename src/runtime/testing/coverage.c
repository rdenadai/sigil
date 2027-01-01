/* The hit bytes of `sigil test --cov` (SEP-122).

   A test binary with probes stores 1 in `sigil_coverage_bits[site]`. The runner creates one file with a byte
   for each site of the run, and every process of every test maps it, so the hits of a process that crashes or
   is killed are already in the file. A process that nothing asked to record writes to memory of its own. */

#include "../portability.h"

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

unsigned char *sigil_coverage_bits;

static unsigned char *shared;
static unsigned char *unrecorded;

static void refuse(void) {
    fputs("coverage: cannot record the hits of this process\n", stderr);
    exit(70);
}

void sigil_coverage_open(long long sites) {
    size_t size = sites > 0 ? (size_t)sites : 1;
    unrecorded = calloc(size, 1);
    if (unrecorded == NULL) refuse();
    const char *filename = getenv("SIGIL_COVERAGE_MAP");
    if (filename != NULL && filename[0] != '\0') {
        struct stat details;
        int descriptor = open(filename, O_RDWR | O_NOFOLLOW | O_CLOEXEC);
        if (descriptor < 0 || fstat(descriptor, &details) != 0 || (size_t)details.st_size < size) refuse();
        shared = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, descriptor, 0);
        if (shared == MAP_FAILED) refuse();
        close(descriptor);
    }
    sigil_coverage_bits = shared != NULL ? shared : unrecorded;
}

/* Discovery is not coverage: the sources of a table are evaluated again with recording off. */
void sigil_coverage_record(int on) { sigil_coverage_bits = on && shared != NULL ? shared : unrecorded; }
