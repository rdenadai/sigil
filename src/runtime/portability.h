#ifndef SIGIL_PORTABILITY_H
#define SIGIL_PORTABILITY_H

/* The runtime keeps a value for the thread that runs, and a pointer that a worker reads without a lock.
 * The compiler of Windows has no _Thread_local and no _Atomic in C, so the runtime names what it needs here and
 * each compiler answers with its own. */

#ifdef _MSC_VER
#define SIGIL_THREAD_LOCAL __declspec(thread)
#define SIGIL_ATOMIC
#else
#define SIGIL_THREAD_LOCAL _Thread_local
#define SIGIL_ATOMIC _Atomic
#endif

#endif
