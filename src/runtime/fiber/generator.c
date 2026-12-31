/* Generators (SEP-041): an Iterator whose values come from a function body
 * running on its own fiber.
 *
 * Internal and unstable: only compiler-generated code calls these functions.
 * A generator starts on its first pull. Each pull resumes its fiber until the
 * body yields a value, returns, or fails; a yield suspends the fiber again.
 * Releasing a suspended generator resumes it once more with `yield` reporting
 * the release, so the body runs its cleanup and returns. Pulls nest: a
 * generator body may pull another generator, never itself. */

#include "../portability.h"
#include "../runtime_internal.h"
#include "fiber.h"

typedef void (*sigil_generator_fn)(void *frame);

typedef struct sigil_generator {
    sigil_fiber *fiber;
    /* Runs the body on the fiber; the frame holds its arguments. */
    sigil_generator_fn entry;
    sigil_generator_fn release_frame;
    void *frame;
    const sigil_type_ops *ops;
    /* The pull in progress: where a yield stores its value, and what the pull returns. */
    void *output;
    uint8_t status;
    uint8_t running;
    uint8_t released;
    uint8_t finished;
    /* What the body ended with, until the pull hands it over. */
    sigil_pipeline_error_value error;
    /* The generator that was running when this one was resumed. */
    struct sigil_generator *outer;
} sigil_generator;

void *sigil_generator_new(sigil_generator_fn entry, sigil_generator_fn release_frame, void *frame,
                          const sigil_type_ops *ops);
uint8_t sigil_generator_yield(const void *value);
void sigil_generator_fail(const sigil_pipeline_error_value *error);

static SIGIL_THREAD_LOCAL sigil_generator *running_generator;

static void die(const char *message) {
    sigil_report("%s", message);
    sigil_stop(SIGIL_ABORT);
}

static void generator_main(void *argument) {
    sigil_generator *generator = argument;
    generator->entry(generator->frame);
    generator->release_frame(generator->frame);
    generator->frame = NULL;
}

/* Run the body until it yields, returns, or fails. */
static void generator_resume(sigil_generator *generator) {
    generator->running = 1;
    generator->outer = running_generator;
    running_generator = generator;
    sigil_fiber_resume(generator->fiber);
    running_generator = generator->outer;
    generator->running = 0;
    if (sigil_fiber_is_finished(generator->fiber)) {
        /* Hand the stack back now: a finished generator may stay referenced for long. */
        sigil_fiber_free(generator->fiber);
        generator->fiber = NULL;
        generator->finished = 1;
    }
}

static uint8_t generator_pull(void *source, void *output, sigil_pipeline_error_value *error) {
    sigil_generator *generator = source;
    if (generator->running) die("generator pulled itself while running");
    if (generator->finished) return 0;
    if (generator->fiber == NULL) generator->fiber = sigil_fiber_new_generator(generator_main, generator);
    generator->output = output;
    generator->status = 0;
    generator_resume(generator);
    generator->output = NULL;
    if (generator->status == 2) {
        *error = generator->error;
        generator->error = (sigil_pipeline_error_value){NULL, NULL};
    }
    return generator->status;
}

static void generator_release(void *source) {
    sigil_generator *generator = source;
    if (generator->running) die("generator released while running");
    if (generator->fiber != NULL && !generator->finished) {
        /* The search for unreachable objects runs no code of the program. What the body holds counts as in use. */
        if (sigil_release_tracer != NULL) return;
        /* Suspended at a yield: finish the body so it releases what it holds. */
        generator->released = 1;
        sigil_release_state state = sigil_class_release_suspend();
        generator_resume(generator);
        sigil_class_release_restore(state);
        if (!generator->finished) die("generator yielded after it was released");
    }
    if (generator->frame != NULL) generator->release_frame(generator->frame);
    /* The cleanup of a released body can fail too, and nobody asks for that error. */
    if (generator->error.code != NULL) sigil_pipeline_error_release(&generator->error);
    free(generator);
}

void *sigil_generator_new(sigil_generator_fn entry, sigil_generator_fn release_frame, void *frame,
                          const sigil_type_ops *ops) {
    sigil_generator *generator = calloc(1, sizeof(*generator));
    if (generator == NULL) sigil_abort_oom();
    generator->entry = entry;
    generator->release_frame = release_frame;
    generator->frame = frame;
    generator->ops = ops;
    return sigil_pull_iterator_new(generator, ops, generator_pull, generator_release);
}

/* Hand an owned value to the pull in progress; return 1 when the generator was
 * released instead of pulled again, and the body must return. */
uint8_t sigil_generator_yield(const void *value) {
    sigil_generator *generator = running_generator;
    if (generator == NULL || generator->released) die("generator yielded after it was released");
    memcpy(generator->output, value, (size_t)generator->ops->size);
    generator->status = 1;
    sigil_fiber_suspend();
    return generator->released;
}

/* The body ended with this error, and hands over its references. */
void sigil_generator_fail(const sigil_pipeline_error_value *error) {
    sigil_generator *generator = running_generator;
    generator->status = 2;
    generator->error = *error;
}
