#ifndef SIGIL_PORTABILITY_H
#define SIGIL_PORTABILITY_H

/* The runtime keeps a value for the thread that runs, and a pointer that a worker reads without a lock.
 * The compiler of Windows has no _Thread_local and no _Atomic in C, so the runtime names what it needs here and
 * each compiler answers with its own. */

#ifdef _MSC_VER
#define SIGIL_THREAD_LOCAL __declspec(thread)
#define SIGIL_NORETURN __declspec(noreturn)
#define SIGIL_ATOMIC
/* The compiler of Windows has no max_align_t in C. The largest type of the platform is the long double, and it
   asks for 16 bytes on x86-64, the same as the max_align_t of the other platforms. */
#define SIGIL_MAX_ALIGNMENT 16
#else
#define SIGIL_THREAD_LOCAL _Thread_local
#define SIGIL_NORETURN _Noreturn
#define SIGIL_ATOMIC _Atomic
#define SIGIL_MAX_ALIGNMENT _Alignof(max_align_t)
#endif

#endif
