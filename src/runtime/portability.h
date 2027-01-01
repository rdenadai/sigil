#ifndef SIGIL_PORTABILITY_H
#define SIGIL_PORTABILITY_H

/* The runtime keeps a value for the thread that runs, and a pointer that a worker reads without a lock.
 * The compiler of Windows has no _Thread_local and no _Atomic in C, so the runtime names what it needs here and
 * each compiler answers with its own. */

#ifdef _MSC_VER
#define SIGIL_THREAD_LOCAL __declspec(thread)
#define SIGIL_NORETURN __declspec(noreturn)
/* A volatile access of an aligned pointer is atomic on x86-64 and, by default, orders the memory around it.
   It is not enough for a read and a write in one step: that still needs stdatomic.h. */
#define SIGIL_ATOMIC volatile
/* The compiler of Windows has no max_align_t in C. Its malloc aligns to 16 bytes on x86-64, the same as the
   max_align_t of the other platforms. */
#define SIGIL_MAX_ALIGNMENT 16
/* The compiler of Windows has no _Alignas in C either. */
#define SIGIL_ALIGNAS(value) __declspec(align(value))
/* It has no _Alignof either, but it answers with __alignof. */
#define SIGIL_ALIGNOF(type) __alignof(type)
/* It has no __builtin_trap either: it traps with the instruction of the debugger. */
#include <intrin.h>
#define SIGIL_TRAP_NOW() __debugbreak()
/* It has no write, dup or flockfile in C: the names it has are the same with an underscore in front. */
#include <io.h>
#define SIGIL_WRITE(fd, bytes, count) _write((fd), (bytes), (unsigned)(count))
#define SIGIL_DUP(fd) _dup(fd)
#define SIGIL_DUP2(from, to) _dup2((from), (to))
#define SIGIL_CLOSE(fd) _close(fd)
#define SIGIL_LOCK_FILE(stream) _lock_file(stream)
#define SIGIL_UNLOCK_FILE(stream) _unlock_file(stream)
#define SIGIL_GETC_UNLOCKED(stream) _getc_nolock(stream)
#define SIGIL_PUTC_UNLOCKED(character, stream) _putc_nolock((character), (stream))
/* It has no strcasecmp: the one it has ignores the case of the letters of the locale. */
#define SIGIL_CASE_EQUAL(left, right) (_stricmp((left), (right)) == 0)
/* It has no locale_t: the one it has is _locale_t, and the locale of the C is made with _create_locale. */
#define SIGIL_LOCALE_TYPE _locale_t
#define SIGIL_CREATE_C_LOCALE() _create_locale(LC_ALL, "C")
#define SIGIL_FREE_LOCALE(locale) _free_locale(locale)
#define SIGIL_STRTOD_L(text, end, locale) _strtod_l((text), (end), (locale))
#define SIGIL_STRTOF_L(text, end, locale) _strtof_l((text), (end), (locale))
/* It has no __attribute__((always_inline)) either: it has __forceinline. */
#define SIGIL_FORCEINLINE static inline __forceinline
/* The type that carries the alignment of the largest type of the platform. It stands in a union with the
   header of a block, so that the block starts where the largest type of the platform would start. */
typedef struct {
    __declspec(align(16)) unsigned char bytes[16];
} sigil_max_alignment;
#else
#include <stddef.h>
#define SIGIL_THREAD_LOCAL _Thread_local
#define SIGIL_NORETURN _Noreturn
#define SIGIL_ATOMIC _Atomic
#define SIGIL_MAX_ALIGNMENT _Alignof(max_align_t)
#define SIGIL_ALIGNAS(value) _Alignas(value)
#define SIGIL_ALIGNOF(type) _Alignof(type)
#define SIGIL_TRAP_NOW() __builtin_trap()
#define SIGIL_WRITE(fd, bytes, count) write((fd), (bytes), (count))
#define SIGIL_DUP(fd) dup(fd)
#define SIGIL_DUP2(from, to) dup2((from), (to))
#define SIGIL_CLOSE(fd) close(fd)
#define SIGIL_LOCK_FILE(stream) flockfile(stream)
#define SIGIL_UNLOCK_FILE(stream) funlockfile(stream)
#define SIGIL_GETC_UNLOCKED(stream) getc_unlocked(stream)
#define SIGIL_PUTC_UNLOCKED(character, stream) putc_unlocked((character), (stream))
#define SIGIL_CASE_EQUAL(left, right) (strcasecmp((left), (right)) == 0)
#define SIGIL_LOCALE_TYPE locale_t
#define SIGIL_CREATE_C_LOCALE() newlocale(LC_ALL_MASK, "C", (locale_t)0)
#define SIGIL_FREE_LOCALE(locale) freelocale(locale)
#define SIGIL_STRTOD_L(text, end, locale) strtod_l((text), (end), (locale))
#define SIGIL_STRTOF_L(text, end, locale) strtof_l((text), (end), (locale))
#define SIGIL_FORCEINLINE static inline __attribute__((always_inline))
typedef max_align_t sigil_max_alignment;
#endif

#endif
