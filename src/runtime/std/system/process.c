#define _DEFAULT_SOURCE
#include "../../portability.h"
#include "../network/streams.h"

#include "../../lists_internal.h"
#include "../../tasks/tasks.h"

#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <sys/stat.h>
#include <unistd.h>

#ifdef __linux__
#include <fcntl.h>
#include <spawn.h>
#include <sys/wait.h>
#include <time.h>
#endif

extern char **environ;

/* Natives of std.system.process: child processes over uv_spawn (SEP-044). Their pipes are the streams of
 * streams/, so they read, write and close like TCP connections.
 *
 * Everything here runs on the loop thread, except sigil_process_id and sigil_process_exit. */

typedef struct sigil_process_child sigil_process_child;

void sigil_process_child_retain(sigil_process_child *child);
void sigil_process_child_release(sigil_process_child *child);

/* The numbers that mode_of in process.sl gives */
enum { INHERIT, PIPE, IGNORE };

/* Option[int32] */
typedef struct {
    uint8_t present;
    int32_t value;
} optional_int;

/* ExitStatus */
typedef struct {
    optional_int code;
    optional_int signal;
} exit_status;

/* Result[ExitStatus, ProcessError] */
typedef struct {
    uint8_t ok;
    exit_status status;
    std_error error;
} status_result;

/* Result[Child, ProcessError] */
typedef struct {
    uint8_t ok;
    sigil_process_child *child;
    std_error error;
} child_result;

/* Result[Pipe, ProcessError] */
typedef struct {
    uint8_t ok;
    sigil_stream *pipe;
    std_error error;
} pipe_result;

typedef struct waiter {
    sigil_task *task;
    sigil_process_child *child;
    struct waiter *previous;
    struct waiter *next;
} waiter;

struct sigil_process_child {
    uint64_t aliases; /* Sigil values that name the child */
    uint64_t holds;   /* wait Tasks, plus the native handle until its close callback */
    uint8_t running;
    uint8_t kill_on_drop;
    uint8_t listed; /* in running_children */
    int32_t pid;
    exit_status status;
    waiter *waiters;
    /* Its pipes, by descriptor. The child holds an alias of each until its own last alias goes. */
    sigil_stream *pipes[3];
    sigil_process_child *previous_running;
    sigil_process_child *next_running;
    uv_process_t handle;
};

/* What sigil_process_start copied, so later changes to the Sigil values do not reach the child. */
typedef struct {
    failure invalid; /* an argument that no child can take, reported when the Task starts */
    char **args;     /* args[0] is the program */
    char **env;
    char *cwd; /* NULL keeps the parent's */
    uint8_t modes[3];
    uint8_t kill_on_drop;
} launch;

/* Children that run, for program exit. The workers share the list: process.exit ends the children of all. */
static sigil_process_child *running_children;
static pthread_mutex_t running_lock = PTHREAD_MUTEX_INITIALIZER;

/* errors */

static cause spawn_cause(int status) {
    switch (status) {
        case UV_ENOENT:
        case UV_ENOTDIR: return because(PROCESS_NOT_FOUND);
        case UV_EACCES:
        case UV_EPERM: return because(PROCESS_PERMISSION_DENIED);
        default: return because_other(PROCESS_OTHER, system_number(status));
    }
}

static void complete_child(sigil_task *task, sigil_process_child *child, const failure *error) {
    child_result *result = allocate(sizeof(*result));
    result->ok = error == NULL;
    if (error != NULL) {
        result->error = failure_error(error);
    } else {
        result->child = child;
        sigil_process_child_retain(child);
    }
    sigil_task_complete(task, result);
}

/* copies */

/* A NUL-terminated copy, or NULL when the string holds a NUL, which no C string can carry. */
static char *c_text(const sigil_string *value) {
    size_t length = (size_t)sigil_string_byte_length(value);
    const uint8_t *bytes = sigil_string_bytes(value);
    if (memchr(bytes, 0, length) != NULL) return NULL;
    char *copy = allocate(length + 1);
    memcpy(copy, bytes, length);
    return copy;
}

static char *copied(const char *value) {
    char *copy = strdup(value);
    if (copy == NULL) sigil_abort_oom();
    return copy;
}

static sigil_string *string_at(const sigil_list *list, uint64_t index) {
    return *(sigil_string **)sigil_list_at(list, index);
}

static void free_texts(char **texts) {
    if (texts == NULL) return;
    for (char **text = texts; *text != NULL; ++text) free(*text);
    free(texts);
}

static void reject(launch *request, const char *reason) {
    if (!request->invalid.happened) request->invalid = failed(because(PROCESS_INVALID_ARGUMENT), "start", reason);
}

static uint8_t is_named(const char *entry, const sigil_list *names) {
    const char *end = strchr(entry, '=');
    size_t length = end != NULL ? (size_t)(end - entry) : strlen(entry);
    for (uint64_t index = 0; index < names->length; ++index) {
        const sigil_string *name = string_at(names, index);
        if (sigil_string_byte_length(name) == length && memcmp(sigil_string_bytes(name), entry, length) == 0) return 1;
    }
    return 0;
}

/* The parent's environment without the names that `names` sets, then `names` with `values`. */
static char **child_environment(launch *request, const sigil_list *names, const sigil_list *values, uint8_t inherit) {
    size_t inherited = 0;
    while (inherit && environ[inherited] != NULL) ++inherited;
    char **env = allocate((inherited + names->length + 1) * sizeof(*env));
    size_t count = 0;
    for (size_t index = 0; index < inherited; ++index) {
        if (!is_named(environ[index], names)) env[count++] = copied(environ[index]);
    }
    for (uint64_t index = 0; index < names->length; ++index) {
        char *name = c_text(string_at(names, index));
        char *value = c_text(string_at(values, index));
        if (name == NULL || name[0] == '\0' || strchr(name, '=') != NULL) {
            reject(request, "an environment name is empty or holds '=' or a NUL character");
        } else if (value == NULL) {
            reject(request, "an environment value holds a NUL character");
        } else {
            env[count] = allocate(strlen(name) + strlen(value) + 2);
            sprintf(env[count++], "%s=%s", name, value);
        }
        free(name);
        free(value);
    }
    return env;
}

/* children */

/* Kill a child that asked for it once nobody has it: the only hold is the one of its native handle. */
static void kill_unwanted(sigil_process_child *child) {
    if (child->aliases == 0 && child->holds == 1 && child->running && child->kill_on_drop) {
        uv_process_kill(&child->handle, SIGKILL);
    }
}

static void drop_hold(sigil_process_child *child) {
    --child->holds;
    kill_unwanted(child);
    if (child->holds == 0 && child->aliases == 0) free(child);
}

static void release_pipes(sigil_process_child *child) {
    for (size_t index = 0; index < 3; ++index) {
        sigil_stream_release(child->pipes[index]);
        child->pipes[index] = NULL;
    }
}

void sigil_process_child_retain(sigil_process_child *child) {
    if (child != NULL) ++child->aliases;
}

/* The last alias closes the pipes, so the child sees the end of its input. A Task that waits for the child has no use
 * for them, and keeping them could make it wait forever. The native handle keeps the record until libuv reaps the
 * child. */
void sigil_process_child_release(sigil_process_child *child) {
    if (sigil_release_tracer != NULL) return;
    if (child == NULL || --child->aliases != 0) return;
    kill_unwanted(child);
    release_pipes(child);
    if (child->holds == 0) free(child);
}

static void link_running(sigil_process_child *child) {
    pthread_mutex_lock(&running_lock);
    child->listed = 1;
    child->next_running = running_children;
    if (running_children != NULL) running_children->previous_running = child;
    running_children = child;
    pthread_mutex_unlock(&running_lock);
}

/* Under the lock. */
static void unlink_running(sigil_process_child *child) {
    if (!child->listed) return;
    child->listed = 0;
    *(child->previous_running != NULL ? &child->previous_running->next_running : &running_children) =
        child->next_running;
    if (child->next_running != NULL) child->next_running->previous_running = child->previous_running;
}

static void complete_status(sigil_task *task, const exit_status *status) {
    status_result *result = allocate(sizeof(*result));
    result->ok = 1;
    result->status = *status;
    sigil_task_complete(task, result);
}

static void handle_closed(uv_handle_t *handle) {
    drop_hold(handle->data);
}

static void exited(uv_process_t *handle, int64_t code, int signal) {
    sigil_process_child *child = handle->data;
    child->running = 0;
    pthread_mutex_lock(&running_lock);
    unlink_running(child);
    pthread_mutex_unlock(&running_lock);
    if (signal != 0) {
        child->status.signal = (optional_int){1, signal};
    } else {
        child->status.code = (optional_int){1, (int32_t)code};
    }
    while (child->waiters != NULL) {
        waiter *waiting = child->waiters;
        child->waiters = waiting->next;
        if (child->waiters != NULL) child->waiters->previous = NULL;
        complete_status(waiting->task, &child->status);
    }
    uv_close((uv_handle_t *)handle, handle_closed);
}

/* The program or the worker ends: no child outlives it, and none is left a zombie, because the loop waits for each
 * exit. */
static void kill_running_children(void) {
    pthread_mutex_lock(&running_lock);
    for (sigil_process_child *child = running_children, *next; child != NULL; child = next) {
        next = child->next_running;
        if (child->handle.loop != sigil_uv_loop()) continue;
        uv_process_kill(&child->handle, SIGKILL);
        unlink_running(child);
    }
    pthread_mutex_unlock(&running_lock);
}

/* start */

/* The program in the absolute folders of PATH. The runtime searches itself, so the result does not depend on the
 * libuv version. Unlike execvp, it skips empty and relative entries, as Go's os/exec does: the child runs in its own
 * working directory, so such an entry would name another file there than the one checked here. */
static int find_program(const char *name, const char *path, char **found) {
    int error = UV_ENOENT;
    for (const char *folder = path;;) {
        const char *end = strchr(folder, ':');
        int length = end != NULL ? (int)(end - folder) : (int)strlen(folder);
        if (length > 0 && folder[0] == '/') {
            char *candidate = allocate((size_t)length + strlen(name) + 2);
            sprintf(candidate, "%.*s/%s", length, folder, name);
            struct stat details;
            if (stat(candidate, &details) == 0 && S_ISREG(details.st_mode)) {
                if (access(candidate, X_OK) == 0) {
                    *found = candidate;
                    return 0;
                }
                error = UV_EACCES;
            }
            free(candidate);
        }
        if (end == NULL) return error;
        folder = end + 1;
    }
}

static const char *search_path(char **env) {
    for (char **entry = env; *entry != NULL; ++entry) {
        if (strncmp(*entry, "PATH=", 5) == 0) return *entry + 5;
    }
    return "/usr/bin:/bin";
}

static sigil_process_child *new_child(const launch *request, uv_stdio_container_t *stdio) {
    sigil_process_child *child = allocate(sizeof(*child));
    child->holds = 1;
    child->kill_on_drop = request->kill_on_drop;
    for (int index = 0; index < 3; ++index) {
        if (request->modes[index] == INHERIT) {
            stdio[index] = (uv_stdio_container_t){.flags = UV_INHERIT_FD, .data.fd = index};
        } else if (request->modes[index] == IGNORE) {
            /* libuv gives the child /dev/null for a standard stream that it ignores. */
            stdio[index] = (uv_stdio_container_t){.flags = UV_IGNORE};
        } else {
            sigil_stream *pipe = sigil_stream_new_pipe(index == 0 ? STREAM_WRITES : STREAM_READS);
            sigil_stream_retain(pipe);
            child->pipes[index] = pipe;
            int direction = index == 0 ? UV_READABLE_PIPE : UV_WRITABLE_PIPE;
            stdio[index] = (uv_stdio_container_t){.flags = UV_CREATE_PIPE | direction};
            stdio[index].data.stream = sigil_stream_handle(pipe);
        }
    }
    return child;
}

static void start_launch(sigil_task *task, void *env) {
    launch *request = env;
    if (request->invalid.happened) {
        complete_child(task, NULL, &request->invalid);
        return;
    }
    const char *program = request->args[0];
    char *found = NULL;
    int status = strchr(program, '/') == NULL ? find_program(program, search_path(request->env), &found) : 0;
    char operation[300];
    snprintf(operation, sizeof(operation), "start '%s'", program);
    if (status != 0) {
        failure error = failed(spawn_cause(status), operation, "the program is not in PATH, or not executable");
        complete_child(task, NULL, &error);
        return;
    }
    uv_stdio_container_t stdio[3];
    sigil_process_child *child = new_child(request, stdio);
    uv_process_options_t options = {
        .exit_cb = exited,
        .file = found != NULL ? found : program,
        .args = request->args,
        .env = request->env,
        .cwd = request->cwd,
        .stdio_count = 3,
        .stdio = stdio,
    };
    /* A child that shares stdout must not print before what the program printed earlier. */
    fflush(stdout);
    fflush(stderr);
    status = uv_spawn(sigil_uv_loop(), &child->handle, &options);
    child->handle.data = child;
    free(found);
    if (status != 0) {
        /* libuv set the handle up, so it closes like any other; the pipes close with the last alias. */
        release_pipes(child);
        uv_close((uv_handle_t *)&child->handle, handle_closed);
        failure error = failed(spawn_cause(status), operation, uv_strerror(status));
        complete_child(task, NULL, &error);
        return;
    }
    sigil_uv_before_close(kill_running_children);
    child->running = 1;
    child->pid = (int32_t)uv_process_get_pid(&child->handle);
    link_running(child);
    complete_child(task, child, NULL);
}

/* The start finishes inside start_launch, so nothing is ever pending. */
static void stop_launch(void *env) {
    (void)env;
}

static void release_launch(void *env) {
    launch *request = env;
    free_texts(request->args);
    free_texts(request->env);
    free(request->cwd);
    free(request);
}

static void release_child_result(void *value) {
    child_result *result = value;
    sigil_process_child_release(result->child);
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_process_start(const sigil_string *program, const sigil_list *args, const sigil_string *cwd,
                                int32_t has_cwd, const sigil_list *names, const sigil_list *values,
                                int32_t inherit_env, int32_t stdin_mode, int32_t stdout_mode, int32_t stderr_mode,
                                int32_t kill_on_drop) {
    launch *request = allocate(sizeof(*request));
    request->args = allocate((args->length + 2) * sizeof(*request->args));
    request->args[0] = c_text(program);
    if (request->args[0] == NULL || request->args[0][0] == '\0') {
        reject(request, "the program name is empty or holds a NUL character");
        free(request->args[0]);
        request->args[0] = copied("");
    }
    for (uint64_t index = 0; index < args->length; ++index) {
        char *argument = c_text(string_at(args, index));
        if (argument == NULL) {
            reject(request, "an argument holds a NUL character");
            argument = copied("");
        }
        request->args[index + 1] = argument;
    }
    if (has_cwd) {
        request->cwd = c_text(cwd);
        if (request->cwd == NULL || request->cwd[0] == '\0') {
            reject(request, "the working directory is empty or holds a NUL character");
        }
    }
    request->env = child_environment(request, names, values, inherit_env != 0);
    request->modes[0] = (uint8_t)stdin_mode;
    request->modes[1] = (uint8_t)stdout_mode;
    request->modes[2] = (uint8_t)stderr_mode;
    request->kill_on_drop = kill_on_drop != 0;
    return sigil_task_new_native(start_launch, stop_launch, request, release_launch, release_child_result);
}

/* wait */

static void start_wait(sigil_task *task, void *env) {
    waiter *waiting = env;
    sigil_process_child *child = waiting->child;
    waiting->task = task;
    if (!child->running) {
        complete_status(task, &child->status);
        return;
    }
    waiting->next = child->waiters;
    if (child->waiters != NULL) child->waiters->previous = waiting;
    child->waiters = waiting;
}

static void stop_wait(void *env) {
    waiter *waiting = env;
    *(waiting->previous != NULL ? &waiting->previous->next : &waiting->child->waiters) = waiting->next;
    if (waiting->next != NULL) waiting->next->previous = waiting->previous;
}

static void release_waiter(void *env) {
    waiter *waiting = env;
    drop_hold(waiting->child);
    free(waiting);
}

static void release_status(void *value) {
    status_result *result = value;
    release_error(&result->error);
    free(result);
}

sigil_task *sigil_process_wait(sigil_process_child *child) {
    waiter *waiting = allocate(sizeof(*waiting));
    waiting->child = child;
    ++child->holds;
    return sigil_task_new_native(start_wait, stop_wait, waiting, release_waiter, release_status);
}

/* the other natives */

void sigil_process_kill(sigil_process_child *child, int32_t signal, none_result *result) {
    *result = (none_result){.ok = 1};
    failure error = {0};
    if (signal < 1 || signal > 64) {
        error = failed(because(PROCESS_INVALID_ARGUMENT), "kill", "the signal must be between 1 and 64");
    } else if (child->running) {
        /* A reaped pid may belong to another process by now, so only a running child gets the signal. */
        int status = uv_process_kill(&child->handle, signal);
        if (status != 0 && status != UV_ESRCH) {
            error = failed(because_other(PROCESS_OTHER, system_number(status)), "kill", uv_strerror(status));
        }
    }
    if (error.happened) {
        result->ok = 0;
        result->error = failure_error(&error);
    }
}

int32_t sigil_process_pid(const sigil_process_child *child) {
    return child->pid;
}

void sigil_process_pipe(sigil_process_child *child, int32_t index, pipe_result *result) {
    *result = (pipe_result){0};
    sigil_stream *pipe = index >= 0 && index < 3 ? child->pipes[index] : NULL;
    if (pipe == NULL) {
        failure error = failed(because(PROCESS_INVALID_ARGUMENT), "pipe", "the stream is not a pipe");
        result->error = failure_error(&error);
        return;
    }
    result->ok = 1;
    result->pipe = pipe;
    sigil_stream_retain(pipe);
}

int32_t sigil_process_id(void) {
    return (int32_t)getpid();
}

/* Ends the process at once: no finally block, Task or module cleanup runs. */
SIGIL_NORETURN void sigil_process_exit(int32_t code) {
    fflush(NULL);
    pthread_mutex_lock(&running_lock);
    for (sigil_process_child *child = running_children; child != NULL; child = child->next_running) {
        kill(child->pid, SIGKILL);
    }
    _exit(code);
}

#ifdef __linux__
/* Private to the compiler's property runner. A signal can interrupt the
 * allocator or arrive on another thread. Leave killing, reaping and file
 * cleanup to the normal Sigil task, never the handler. */
_Static_assert(ATOMIC_INT_LOCK_FREE == 2, "property signals require lock-free int");
static atomic_int property_signal;
static const int property_signals[] = {SIGTERM, SIGHUP};
static struct sigaction property_previous[2];

static void interrupt_property(int number) {
    atomic_store_explicit(&property_signal, number, memory_order_relaxed);
}

int32_t sigilc_property_signal(void) {
    return atomic_load_explicit(&property_signal, memory_order_relaxed);
}

int32_t sigilc_property_signals(int32_t enable) {
    struct sigaction action = {.sa_handler = interrupt_property, .sa_flags = SA_RESTART | SA_ONSTACK};
    sigemptyset(&action.sa_mask);
    if (enable) atomic_store_explicit(&property_signal, 0, memory_order_relaxed);
    for (size_t i = 0; i < sizeof(property_signals) / sizeof(property_signals[0]); ++i) {
        int number = property_signals[i];
        struct sigaction *previous = &property_previous[i];
        if (enable) {
            /* Preserve inherited ignores (e.g. nohup) and existing handlers. */
            if (sigaction(number, NULL, previous) != 0 || previous->sa_handler != SIG_DFL ||
                sigaction(number, &action, NULL) != 0) previous->sa_handler = SIG_ERR;
        } else if (previous->sa_handler != SIG_ERR) {
            sigaction(number, previous, NULL);
        }
    }
    return sigilc_property_signal();
}

/* Each package command owns a process group. Stop its helpers too if we cannot enforce the deadline. */
static int sigilc_stop_package_child(pid_t child, int error) {
    (void)kill(-child, SIGKILL);
    while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
    return -error;
}

static int sigilc_wait_package_child(pid_t child) {
    int status;
    struct timespec start;
    if (clock_gettime(CLOCK_MONOTONIC, &start) != 0) return sigilc_stop_package_child(child, errno);
    for (;;) {
        pid_t done = waitpid(child, &status, WNOHANG);
        if (done == child) break;
        if (done < 0 && errno != EINTR) return -errno;
        struct timespec now;
        if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return sigilc_stop_package_child(child, errno);
        if (now.tv_sec - start.tv_sec >= 600) return sigilc_stop_package_child(child, ETIMEDOUT);
        (void)nanosleep(&(struct timespec){.tv_nsec = 10000000}, NULL);
    }
    return WIFEXITED(status) ? WEXITSTATUS(status) : WIFSIGNALED(status) ? 128 + WTERMSIG(status) : -ECHILD;
}

/* A Git hook can export the checkout's paths even when its child names another repository. */
static int sigilc_git_repository_variable(const char *value) {
    static const char *const names[] = {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES=", "GIT_COMMON_DIR=", "GIT_DIR=", "GIT_GRAFT_FILE=",
        "GIT_IMPLICIT_WORK_TREE=", "GIT_INDEX_FILE=", "GIT_INTERNAL_SUPER_PREFIX=", "GIT_NAMESPACE=",
        "GIT_NO_REPLACE_OBJECTS=", "GIT_OBJECT_DIRECTORY=", "GIT_PREFIX=", "GIT_QUARANTINE_PATH=",
        "GIT_REPLACE_REF_BASE=", "GIT_SHALLOW_FILE=", "GIT_WORK_TREE="
    };
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); ++i) {
        if (strncmp(value, names[i], strlen(names[i])) == 0) return 1;
    }
    return 0;
}

/* Only Git redirects its diagnostics. Keep the test report on the caller's streams. */
static int sigilc_package_child(char **arguments, const char *input, const char *output) {
    size_t length = 0;
    while (environ[length] != NULL) ++length;
    char **environment = calloc(length + 4, sizeof(*environment));
    if (environment == NULL) return -ENOMEM;
    size_t copied = 0;
    int ssh_configured = 0;
    for (size_t i = 0; i < length; ++i) {
        const char *item = environ[i];
        if (strncmp(item, "GIT_TERMINAL_PROMPT=", 20) == 0 || sigilc_git_repository_variable(item)) continue;
        if (strncmp(item, "GIT_SSH=", 8) == 0 || strncmp(item, "GIT_SSH_COMMAND=", 16) == 0) ssh_configured = 1;
        environment[copied++] = environ[i];
    }
    environment[copied++] = "GIT_TERMINAL_PROMPT=0";
    environment[copied++] = "GIT_NO_REPLACE_OBJECTS=1";
    if (!ssh_configured) environment[copied++] = "GIT_SSH_COMMAND=ssh -o BatchMode=yes";

    posix_spawn_file_actions_t actions;
    int error = posix_spawn_file_actions_init(&actions);
    if (error != 0) {
        free(environment);
        return -error;
    }
    error = posix_spawn_file_actions_addopen(&actions, STDIN_FILENO, *input == 0 ? "/dev/null" : input,
                                            O_RDONLY | O_NOFOLLOW, 0);
    if (error == 0 && output != NULL)
        error = posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, output,
                                                O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0600);
    if (error == 0 && output != NULL)
        error = posix_spawn_file_actions_addopen(&actions, STDERR_FILENO, "/dev/null", O_WRONLY, 0);
    posix_spawnattr_t attributes;
    int initialized = 0;
    if (error == 0) {
        error = posix_spawnattr_init(&attributes);
        initialized = error == 0;
    }
    if (error == 0) error = posix_spawnattr_setpgroup(&attributes, 0);
    if (error == 0) error = posix_spawnattr_setflags(&attributes, POSIX_SPAWN_SETPGROUP);
    pid_t child;
    if (error == 0) error = posix_spawnp(&child, arguments[0], &actions, &attributes, arguments, environment);
    if (initialized) posix_spawnattr_destroy(&attributes);
    posix_spawn_file_actions_destroy(&actions);
    free(environment);
    return error == 0 ? sigilc_wait_package_child(child) : -error;
}

/* The synchronous compiler driver passes Git arguments through argv.
 * Its redirections live inside a private work directory. The caller supplies
 * packed NUL-terminated arguments, excluding argv[0]. */
int32_t sigilc_git_run(char *packed, int64_t count, int64_t size, const char *input, const char *output) {
    if (count <= 0 || count > 64 || size < count || (uint64_t)size > SIZE_MAX) return -EINVAL;
    char *arguments[66] = {"git"};
    char *cursor = packed;
    char *end = packed + size;
    for (int64_t i = 0; i < count; ++i) {
        char *zero = memchr(cursor, 0, (size_t)(end - cursor));
        if (zero == NULL) return -EINVAL;
        arguments[i + 1] = cursor;
        cursor = zero + 1;
    }
    if (cursor != end) return -EINVAL;

    return sigilc_package_child(arguments, input, output);
}

/* The synchronous package command validates the private copy before changing the index. */
int32_t sigilc_publish_test(char *executable, char *build, char *tree) {
    char *arguments[] = {executable, "test", "--build-dir", build, tree, NULL};
    return sigilc_package_child(arguments, "", NULL);
}
#endif
