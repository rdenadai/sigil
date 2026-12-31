"""C symbols that the compiler and its runtime use, which extern declarations must not disturb."""

from __future__ import annotations

import re

# C functions that generated code declares itself, as (parameters, return) LLVM type keys. Codegen
# declares them from this table, so an import of one must declare the same LLVM function.
COMPILER_C_FUNCTIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "abort": ((), "void"),
    "atoi": (("pointer",), "i32"),
    "free": (("pointer",), "void"),
    "malloc": (("i64",), "pointer"),
    "putchar": (("i32",), "i32"),
    "strcmp": (("pointer", "pointer"), "i32"),
}

# Symbols that the C runtime, the parts for async code, workers and SQLite included, takes from the C library: `nm -u` of its objects, without
# the symbols they define and without names that start with `_`. glibc's `__isoc23_` aliases count as the plain
# name. A test rebuilds the runtime and checks this list.
RUNTIME_C_SYMBOLS = frozenset(
    {
        "abort", "aligned_alloc", "atexit", "exit", "calloc", "chmod", "clearerr", "clock_gettime", "close", "closedir", "dup2",
        "environ", "fchmod", "fchown", "fclose", "fcntl", "fdopen", "fdopendir", "fegetround", "feof", "ferror", "fflush", "fileno",
        "fprintf", "fputc", "fputs", "fread", "free", "fseeko", "fstat", "fsync", "ftello", "ftruncate",
        "ftrylockfile", "fwrite",
        "getauxval", "getcwd", "getdelim", "getenv", "getpid", "getrlimit", "htons", "lstat", "malloc", "memchr", "memcmp", "memcpy", "memmove",
        "memset", "mkdir", "mkdtemp", "mmap", "mprotect", "munmap", "nanosleep", "open", "openat", "opendir", "poll",
        "printf", "puts", "qsort", "raise", "read", "readdir", "readlink", "realloc", "realpath", "rename",
        "rewinddir", "rmdir", "sigaction", "sigaltstack", "sigemptyset", "signal", "snprintf", "stat", "stderr",
        "stdin", "stdout", "stpcpy", "strcasecmp", "strchr", "strcmp", "strcpy", "strcspn", "strdup", "strerror", "strlen", "strncmp",
        "strndup", "strrchr", "strspn", "strtoll", "symlink", "unlink", "unlinkat", "uv_async_init",
        "uv_async_send", "uv_buf_init", "uv_cancel", "uv_close", "uv_cond_init", "uv_cond_signal", "uv_cond_timedwait", "uv_cond_wait",
        "uv_freeaddrinfo", "uv_getaddrinfo", "uv_handle_get_type", "uv_ip4_name", "uv_ip6_name", "uv_is_closing",
        "uv_loop_close", "uv_loop_init", "uv_mutex_init", "uv_mutex_lock", "uv_mutex_unlock", "uv_queue_work",
        "uv_read_start", "uv_read_stop", "uv_run", "uv_strerror", "uv_tcp_connect", "uv_tcp_init", "uv_thread_create",
        "uv_timer_init", "uv_timer_start", "uv_timer_stop", "uv_update_time", "uv_walk", "uv_write", "write",
        "access", "isatty", "kill", "sprintf", "uv_pipe_init", "uv_process_get_pid", "uv_process_kill", "uv_spawn",
        "accept4", "bind", "getsockname", "getsockopt", "htonl", "listen", "ntohs", "setsockopt", "socket",
        "uv_idle_init", "uv_idle_start", "uv_idle_stop", "uv_inet_ntop", "uv_poll_init", "uv_poll_start", "uv_poll_stop",
        "uv_tcp_open", "uv_translate_sys_error",
        "newlocale", "strtod_l", "strtof_l", "geteuid", "getuid", "posix_fallocate", "shm_open", "shm_unlink", "fopen",
        "posix_spawn_file_actions_addopen", "posix_spawn_file_actions_destroy", "posix_spawn_file_actions_init",
        "posix_spawnattr_destroy", "posix_spawnattr_init", "posix_spawnattr_setflags", "posix_spawnattr_setpgroup",
        "posix_spawnp",
        "pwrite", "strtoull", "getppid", "getrandom", "prctl", "dup", "flockfile", "freelocale", "funlockfile", "getc_unlocked",
        "pthread_attr_destroy", "pthread_attr_init", "pthread_attr_setdetachstate", "pthread_attr_setstacksize",
        "pthread_cond_destroy", "pthread_cond_init", "pthread_cond_signal", "pthread_cond_wait", "pthread_create",
        "pthread_mutex_destroy", "pthread_mutex_init", "pthread_mutex_lock", "pthread_mutex_unlock",
        "putc_unlocked", "sched_getaffinity", "vfprintf", "vsnprintf", "waitpid",
        "acos", "asin", "atan", "atan2", "ceil", "cos", "exp", "expm1", "floor", "log",
        "log10", "log1p", "log2", "pow", "rint", "sin", "sqrt", "tan", "trunc", "fmax", "frexp", "ldexp",
        "crc32", "dlclose", "dlopen", "dlsym", "get_crc_table", "pread", "usleep",
        "alarm", "pthread_cond_timedwait", "pthread_once", "sigaddset", "uv_hrtime", "uv_pipe", "uv_poll_init",
        "uv_poll_start", "uv_unref",
        "accept4", "bind", "getsockname", "getsockopt", "htonl", "listen", "ntohs", "setsockopt", "socket",
        "uv_idle_init", "uv_idle_start", "uv_idle_stop", "uv_inet_ntop", "uv_poll_stop", "uv_tcp_open",
        "uv_translate_sys_error",
        "deflate", "deflateEnd", "deflateInit2_", "deflateReset", "inflate", "inflateEnd", "inflateInit2_", "inflateReset",
        "fopencookie", "setvbuf", "atoi", "dirfd", "fork", "sigprocmask",
        "sqlite3_bind_blob64", "sqlite3_bind_double", "sqlite3_bind_int64", "sqlite3_bind_null",
        "sqlite3_bind_parameter_count", "sqlite3_bind_parameter_index", "sqlite3_bind_parameter_name",
        "sqlite3_bind_text64", "sqlite3_busy_handler", "sqlite3_changes64", "sqlite3_clear_bindings",
        "sqlite3_close_v2", "sqlite3_column_blob", "sqlite3_column_bytes", "sqlite3_column_count",
        "sqlite3_column_double", "sqlite3_column_int64", "sqlite3_column_name", "sqlite3_column_text",
        "sqlite3_column_type", "sqlite3_db_config", "sqlite3_db_readonly", "sqlite3_errmsg", "sqlite3_exec",
        "sqlite3_extended_errcode", "sqlite3_finalize", "sqlite3_get_autocommit", "sqlite3_last_insert_rowid",
        "sqlite3_open_v2", "sqlite3_prepare_v2", "sqlite3_prepare_v3",
        "sqlite3_progress_handler", "sqlite3_reset", "sqlite3_set_authorizer", "sqlite3_sql", "sqlite3_step", "sqlite3_stmt_status",
        "sqlite3_stricmp", "sqlite3_system_errno", "sqlite3_total_changes64",
        "EVP_PBE_scrypt", "RAND_bytes", "recv", "uv_fileno",
        "dprintf", "gmtime_r", "pthread_sigmask", "sigismember", "sigpending", "sigwait", "strftime",
        "ASN1_TIME_to_tm", "BIO_ctrl", "BIO_new", "BIO_s_mem", "BIO_write_ex", "ERR_clear_error",
        "ERR_peek_error", "ERR_reason_error_string", "SSL_CTX_ctrl", "SSL_CTX_free", "SSL_CTX_get_cert_store",
        "SSL_CTX_new", "SSL_CTX_set_default_passwd_cb", "SSL_CTX_set_default_passwd_cb_userdata",
        "SSL_CTX_set_default_verify_paths", "SSL_CTX_set_num_tickets", "SSL_CTX_set_options", "SSL_CTX_up_ref",
        "SSL_CTX_use_PrivateKey_file", "SSL_CTX_use_certificate_chain_file", "SSL_ctrl", "SSL_do_handshake",
        "SSL_free", "SSL_get0_param", "SSL_get_error", "SSL_get_ex_data", "SSL_get_ex_data_X509_STORE_CTX_idx",
        "SSL_new", "SSL_read_ex", "SSL_set_accept_state", "SSL_set_bio", "SSL_set_connect_state", "SSL_set_ex_data",
        "SSL_set_verify", "SSL_shutdown", "SSL_write_ex", "TLS_client_method", "TLS_server_method",
        "X509_STORE_CTX_get_current_cert", "X509_STORE_CTX_get_error", "X509_STORE_CTX_get_error_depth",
        "X509_STORE_CTX_get_ex_data", "X509_STORE_load_file", "X509_STORE_set_flags", "X509_VERIFY_PARAM_set1_host",
        "X509_VERIFY_PARAM_set1_ip_asc", "X509_VERIFY_PARAM_set_hostflags", "X509_get0_notAfter",
        "X509_get0_notBefore", "X509_verify_cert_error_string",
    }
)  # fmt: skip
# What libuv calls for its loop, sockets, DNS lookups and child processes. An export in the program replaces it there too.
LIBUV_C_SYMBOLS = frozenset(
    {
        "accept", "accept4", "bind", "connect", "epoll_create1", "epoll_ctl", "epoll_pwait", "eventfd", "fcntl",
        "freeaddrinfo", "getaddrinfo", "getpeername", "getsockname", "getsockopt", "ioctl", "listen", "pipe2",
        "readv", "recvmsg", "sendmsg", "setsockopt", "shutdown", "socket", "writev",
        "chdir", "execvp", "fork", "waitpid",
    }
)  # fmt: skip
# An export with one of these names would replace the C function the compiled program calls.
RESERVED_C_SYMBOLS = RUNTIME_C_SYMBOLS | LIBUV_C_SYMBOLS | COMPILER_C_FUNCTIONS.keys()

# Words a generated C header cannot use as a name: C11 and C23 keywords, C++ keywords, and the names that
# <stdbool.h> and <stdint.h> define for the types the header uses.
C_HEADER_WORDS = frozenset(
    """
    auto break case char const continue default do double else enum extern float for goto if inline int long
    register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while
    _Alignas _Alignof _Atomic _Bool _Complex _Generic _Imaginary _Noreturn _Static_assert _Thread_local
    alignas alignof bool constexpr false nullptr static_assert thread_local true typeof typeof_unqual
    and and_eq asm bitand bitor catch char8_t char16_t char32_t class compl concept consteval constinit const_cast
    co_await co_return co_yield decltype delete dynamic_cast explicit export friend mutable namespace new noexcept
    not not_eq operator or or_eq private protected public reinterpret_cast requires static_cast template this throw
    try typeid typename using virtual wchar_t xor xor_eq
    int8_t uint8_t int32_t int64_t
    """.split()
)
# C reserves names that start with `_` and an uppercase letter or `_`, C++ every name with `__`, and <stdint.h>
# defines limit and constant macros.
_RESERVED_C_IDENTIFIER = re.compile(r"_[A-Z_].*|.*__.*|(U?INT\w*|SIZE|PTRDIFF|WCHAR|WINT|SIG_ATOMIC)_(MIN|MAX|C)")


def is_reserved_c_name(name: str) -> bool:
    """Report whether a generated C header cannot declare `name`."""
    return name in C_HEADER_WORDS or _RESERVED_C_IDENTIFIER.fullmatch(name) is not None


__all__ = ["COMPILER_C_FUNCTIONS", "RESERVED_C_SYMBOLS", "RUNTIME_C_SYMBOLS", "is_reserved_c_name"]
