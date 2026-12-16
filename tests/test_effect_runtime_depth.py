"""Runtime frame traversal must preserve synchronous ownership at arbitrary depth."""

import subprocess
import sys
from pathlib import Path

import pytest

resource = pytest.importorskip("resource", reason="POSIX stack limits are required")

ROOT = Path(__file__).resolve().parents[1]

# Generated callbacks defer their children to the runtime, so their depth is
# unbounded. Hand-written C callbacks that visit children directly stay bounded
# by the native stack; they are exercised at a depth that fits.
CALLBACK_DEPTH = 500


@pytest.fixture(scope="module")
def frame_program(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("effect_frames")
    source = directory / "frames.c"
    source.write_text(r"""
#include "runtime_internal.h"
#include <assert.h>
#include <stdlib.h>
#include <string.h>

typedef struct node { int id; struct node *child; } node;
static int events[32], count;
static int deep_clones;
static int depth_limit = 50000;
static node *live_root;
static node *reentrant_node;
static node *expected_context;
static void record(int event) { assert(count < 32); events[count++] = event; }
static void cleanup(void *data) { record(100 + ((node *)data)->id); }
static void context_cleanup(void *data) { record(200 + ((node *)data)->id); }
static void release_node(void *data) {
    node *n = data;
    if (n->id == 2 && live_root != NULL) assert(live_root->id == 1);
    if (n->id < 10) record(300 + n->id);
    sigil_effect_frame_release(n->child);
    if (n->id < 10) record(400 + n->id);
}
static void clone_node(void *data) {
    node *n = data;
    if (n->id == 10) ++deep_clones;
    n->child = sigil_effect_frame_clone(n->child);
}
static void noop(void *data) { (void)data; }
static node *make_node(int id, node *child) {
    node value = {id, child};
    return sigil_effect_frame_new_owned(&value, sizeof(value), clone_node, release_node);
}
static void depth(const char *mode) {
    node *head = NULL;
    node *tail = NULL;
    int callback = strncmp(mode, "callback", 8) == 0;
    int context = strncmp(mode, "context", 7) == 0;
    for (int i = 0; i < depth_limit; i++) {
        node *next = make_node(10, callback ? head : NULL);
        if (tail == NULL) tail = next;
        if (context && head != NULL) {
            sigil_effect_frame_set_cleanup_context(next, noop, head);
        } else if (!callback && !context) {
            sigil_effect_frame_set_ancestor(next, head);
            sigil_effect_frame_release(head);
        }
        head = next;
    }
    if (!callback && !context) sigil_effect_frame_set_cleanup_context(head, noop, sigil_effect_frame_hold(tail));
    if (strstr(mode, "release") == NULL) {
        node *copy = sigil_effect_frame_clone(head);
        assert(deep_clones == depth_limit);
        sigil_effect_frame_release(copy);
    }
    sigil_effect_frame_release(head);
}
static void aliases_and_order(void) {
    node *shared = make_node(2, NULL);
    node *root = make_node(1, sigil_effect_frame_hold(shared));
    sigil_effect_frame_set_ancestor(root, shared);
    sigil_effect_frame_set_cleanup(root, cleanup);
    sigil_effect_frame_set_cleanup_context(root, context_cleanup, sigil_effect_frame_hold(shared));
    node *copy = sigil_effect_frame_clone(root);
    node *copy_shared = sigil_effect_frame_hold(copy->child);
    sigil_effect_frame_release(copy);
    assert(count == 4);
    assert(events[0] == 101 && events[1] == 202 && events[2] == 301 && events[3] == 401);
    sigil_effect_frame_release(copy_shared);
    assert(count == 6 && events[4] == 302 && events[5] == 402);
    count = 0;
    sigil_effect_frame_release(root);
    assert(count == 4);
    sigil_effect_frame_release(shared);
    assert(count == 6);
}
static void synchronous_release(void) {
    node *child = make_node(2, NULL);
    node *root = make_node(1, child);
    sigil_effect_frame_release(root);
    assert(count == 4);
    assert(events[0] == 301 && events[1] == 302 && events[2] == 402 && events[3] == 401);
}
static void ancestor_order(void) {
    node *ancestor = make_node(2, NULL);
    node *root = make_node(1, NULL);
    sigil_effect_frame_set_ancestor(root, ancestor);
    sigil_effect_frame_release(ancestor);
    sigil_effect_frame_set_cleanup(root, cleanup);
    sigil_effect_frame_set_cleanup(ancestor, cleanup);
    live_root = root;
    sigil_effect_frame_release(root);
    live_root = NULL;
    assert(count == 6);
    assert(events[0] == 101 && events[1] == 301 && events[2] == 401);
    assert(events[3] == 102 && events[4] == 302 && events[5] == 402);
}
static void reentrant_cleanup(void *data) {
    context_cleanup(data);
    sigil_effect_frame_release(reentrant_node);
    record(703);
}
static void context_order(void) {
    node *root = make_node(1, NULL);
    node *child = make_node(2, NULL);
    node *nested = make_node(3, NULL);
    node *ancestor = make_node(4, NULL);
    reentrant_node = make_node(5, NULL);
    sigil_effect_frame_set_cleanup(root, cleanup);
    sigil_effect_frame_set_cleanup(child, cleanup);
    sigil_effect_frame_set_cleanup(nested, cleanup);
    sigil_effect_frame_set_cleanup(ancestor, cleanup);
    sigil_effect_frame_set_cleanup_context(child, reentrant_cleanup, nested);
    sigil_effect_frame_set_cleanup_context(root, context_cleanup, child);
    sigil_effect_frame_set_cleanup_context(root, context_cleanup, sigil_effect_frame_hold(ancestor));
    sigil_effect_frame_set_ancestor(root, ancestor);
    sigil_effect_frame_release(ancestor);
    sigil_effect_frame_release(root);
    int expected[] = {101, 202, 102, 203, 305, 405, 703, 103, 303, 403,
                      302, 402, 204, 301, 401, 104, 304, 404};
    assert(count == (int)(sizeof(expected) / sizeof(expected[0])));
    for (int i = 0; i < count; i++) assert(events[i] == expected[i]);
}
static void ordered_clone(void *data) {
    node *n = data;
    record(500 + n->id);
    n->child = sigil_effect_frame_clone(n->child);
}
static node *ordered_node(int id, node *child) {
    node value = {id, child};
    return sigil_effect_frame_new_owned(&value, sizeof(value), ordered_clone, release_node);
}
static void clone_order_and_alias(void) {
    node *ancestor = ordered_node(2, NULL);
    node *context = ordered_node(3, sigil_effect_frame_hold(ancestor));
    node *root = ordered_node(1, NULL);
    sigil_effect_frame_set_ancestor(root, ancestor);
    sigil_effect_frame_set_cleanup_context(root, context_cleanup, context);
    node *copy = sigil_effect_frame_clone(root);
    assert(count == 3 && events[0] == 501 && events[1] == 502 && events[2] == 503);
    count = 0;
    sigil_effect_frame_release(copy);
    assert(count == 7);
    assert(events[0] == 203 && events[1] == 303 && events[2] == 403);
    assert(events[3] == 301 && events[4] == 401 && events[5] == 302 && events[6] == 402);
    count = 0;
    sigil_effect_frame_release(root);
    sigil_effect_frame_release(ancestor);
}
static void clone_cycle(void) {
    node *root = make_node(1, NULL);
    root->child = sigil_effect_frame_hold(root);
    sigil_effect_frame_set_ancestor(root, root);
    node *copy = sigil_effect_frame_clone(root);
    assert(copy != root && copy->child == copy);
    sigil_effect_frame_set_ancestor(copy, NULL);
    sigil_effect_frame_set_ancestor(root, NULL);
    copy->child = NULL;
    root->child = NULL;
    sigil_effect_frame_release(copy);
    sigil_effect_frame_release(copy);
    sigil_effect_frame_release(root);
    sigil_effect_frame_release(root);
}
static void verify_context(void *data) { assert(data == expected_context); }
static void clone_context_cycle(void) {
    node *root = make_node(1, NULL);
    sigil_effect_frame_set_cleanup_context(root, verify_context, sigil_effect_frame_hold(root));
    node *copy = sigil_effect_frame_clone(root);
    assert(copy != root);
    node *holder = make_node(10, NULL);
    sigil_effect_frame_transfer_cleanup_context(copy, holder);
    expected_context = copy;
    sigil_effect_frame_release(copy);
    sigil_effect_frame_release(holder);
    holder = make_node(10, NULL);
    sigil_effect_frame_transfer_cleanup_context(root, holder);
    expected_context = root;
    sigil_effect_frame_release(root);
    sigil_effect_frame_release(holder);
}
static void deferred_clone(void *data) {
    node *n = data;
    if (n->id == 10) ++deep_clones;
    sigil_effect_frame_defer_clone((void **)&n->child);
}
static void deferred_release(void *data) {
    node *n = data;
    if (n->id < 10) record(300 + n->id);
    sigil_effect_frame_defer_release(n->child);
}
static node *deferred_node(int id, node *child) {
    node value = {id, child};
    return sigil_effect_frame_new_owned(&value, sizeof(value), deferred_clone, deferred_release);
}
static void set_owned_ancestor(node *frame, node *ancestor) {
    sigil_effect_frame_set_ancestor(frame, ancestor);
    sigil_effect_frame_release(ancestor);
}
static void deferred_order(void) {
    /* 1 owns 2 in its payload and 5 as ancestor; 2 owns 3 and ancestor 4. */
    node *nodes[6] = {0};
    for (int i = 5; i > 0; i--) nodes[i] = deferred_node(i, NULL);
    for (int i = 1; i < 6; i++) sigil_effect_frame_set_cleanup(nodes[i], cleanup);
    nodes[1]->child = nodes[2];
    nodes[2]->child = nodes[3];
    set_owned_ancestor(nodes[2], nodes[4]);
    set_owned_ancestor(nodes[1], nodes[5]);
    node *copy = sigil_effect_frame_clone(nodes[1]);
    assert(copy->child != nodes[2] && copy->child->child != nodes[3]);
    int expected[] = {101, 301, 102, 302, 103, 303, 104, 304, 105, 305};
    for (int pass = 0; pass < 2; pass++) {
        count = 0;
        sigil_effect_frame_release(pass == 0 ? copy : nodes[1]);
        assert(count == (int)(sizeof(expected) / sizeof(expected[0])));
        for (int i = 0; i < count; i++) assert(events[i] == expected[i]);
    }
}
static void deferred_aliases(void) {
    node *shared = deferred_node(3, NULL);
    node *child = deferred_node(2, sigil_effect_frame_hold(shared));
    node *root = deferred_node(1, child);
    set_owned_ancestor(root, shared);
    node *copy = sigil_effect_frame_clone(root);
    assert(copy->child != child && copy->child->child != shared);
    node *copy_shared = copy->child->child;
    sigil_effect_frame_set_cleanup_context(copy, verify_context, sigil_effect_frame_hold(copy_shared));
    expected_context = copy_shared;
    node *again = sigil_effect_frame_clone(copy);
    expected_context = again->child->child;
    assert(expected_context != copy_shared);
    sigil_effect_frame_release(again);
    expected_context = copy_shared;
    sigil_effect_frame_release(copy);
    count = 0;
    sigil_effect_frame_release(root);
    assert(count == 3 && events[2] == 303);
}
static node *reentrant_source;
static void cloning_cleanup(void *data) {
    (void)data;
    node *copy = sigil_effect_frame_clone(reentrant_source);
    assert(copy != reentrant_source);
    assert(copy->child != reentrant_source->child);
    assert(copy->child->child != reentrant_source->child->child);
    sigil_effect_frame_release(copy);
    record(700);
}
static void deferred_reentrant(void) {
    /* The cleanup belongs to a nested child, so it runs while 1 is released. */
    reentrant_source = deferred_node(10, deferred_node(10, deferred_node(10, NULL)));
    node *child = deferred_node(2, NULL);
    node *root = deferred_node(1, deferred_node(3, child));
    sigil_effect_frame_set_cleanup(child, cloning_cleanup);
    sigil_effect_frame_release(root);
    assert(count == 4);
    assert(events[0] == 301 && events[1] == 303 && events[2] == 700 && events[3] == 302);
    sigil_effect_frame_release(reentrant_source);
}
static void deferred_depth(void) {
    node *head = NULL;
    for (int i = 0; i < depth_limit; i++) head = deferred_node(10, head);
    node *copy = sigil_effect_frame_clone(head);
    assert(deep_clones == depth_limit);
    sigil_effect_frame_release(copy);
    sigil_effect_frame_release(head);
}
static void deferred_outside_operation(void) {
    node value = {1, deferred_node(2, NULL)};
    node *original = value.child;
    node *root = sigil_effect_frame_new(&value, sizeof(value), deferred_clone, deferred_release);
    assert(root->child != original && root->child->id == 2);
    deferred_release(&value);
    assert(count == 2 && events[0] == 301 && events[1] == 302);
    sigil_effect_frame_release(root);
    assert(count == 4);
}
int main(int argc, char **argv) {
    assert(argc >= 2);
    if (argc > 2) depth_limit = atoi(argv[2]);
    if (strcmp(argv[1], "aliases") == 0) aliases_and_order();
    else if (strcmp(argv[1], "synchronous") == 0) synchronous_release();
    else if (strcmp(argv[1], "ancestor_order") == 0) ancestor_order();
    else if (strcmp(argv[1], "context_order") == 0) context_order();
    else if (strcmp(argv[1], "clone_order") == 0) clone_order_and_alias();
    else if (strcmp(argv[1], "clone_cycle") == 0) clone_cycle();
    else if (strcmp(argv[1], "clone_context_cycle") == 0) clone_context_cycle();
    else if (strcmp(argv[1], "deferred_order") == 0) deferred_order();
    else if (strcmp(argv[1], "deferred_aliases") == 0) deferred_aliases();
    else if (strcmp(argv[1], "deferred_reentrant") == 0) deferred_reentrant();
    else if (strcmp(argv[1], "deferred_depth") == 0) deferred_depth();
    else if (strcmp(argv[1], "deferred_outside_operation") == 0) deferred_outside_operation();
    else depth(argv[1]);
    return 0;
}
""")
    output = directory / "frames"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(ROOT / "src/runtime"),
            str(source),
            str(ROOT / "src/runtime/effects.c"),
            "-o",
            str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return output


@pytest.mark.parametrize(
    "mode",
    [
        "aliases",
        "synchronous",
        "ancestor_order",
        "context_order",
        "clone_order",
        "clone_cycle",
        "clone_context_cycle",
        "release",
        "clone",
        "callback_release",
        "callback_clone",
        "context_release",
        "context_clone",
        "deferred_order",
        "deferred_aliases",
        "deferred_reentrant",
        "deferred_depth",
        "deferred_outside_operation",
    ],
)
def test_frame_traversal(frame_program: Path, mode: str) -> None:
    def limit_stack() -> None:
        resource.setrlimit(resource.RLIMIT_STACK, (256 * 1024, 256 * 1024))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    command = [str(frame_program), mode]
    if mode.startswith("callback"):
        command.append(str(CALLBACK_DEPTH))
    result = subprocess.run(command, capture_output=True, text=True, preexec_fn=limit_stack, timeout=30, check=False)
    assert result.returncode == 0, f"{mode}: exit {result.returncode}, stderr: {result.stderr}"


def test_ancestor_release_keeps_descendant_alive(frame_program: Path, tmp_path: Path) -> None:
    if sys.platform != "linux":
        pytest.skip("AddressSanitizer link flags are Linux-specific")
    asan = subprocess.run(["cc", "-print-file-name=libasan.so"], capture_output=True, text=True, check=True)
    if not Path(asan.stdout.strip()).is_file():
        pytest.skip("AddressSanitizer runtime is unavailable")
    output = tmp_path / "frames_asan"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-fsanitize=address",
            "-fno-omit-frame-pointer",
            "-no-pie",
            "-I",
            str(ROOT / "src/runtime"),
            str(frame_program.with_suffix(".c")),
            str(ROOT / "src/runtime/effects.c"),
            "-o",
            str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    for mode in (
        "ancestor_order",
        "context_order",
        "clone_order",
        "clone_cycle",
        "clone_context_cycle",
        "clone",
        "context_release",
        "context_clone",
        "deferred_order",
        "deferred_aliases",
        "deferred_reentrant",
        "deferred_depth",
        "deferred_outside_operation",
    ):
        result = subprocess.run([str(output), mode], capture_output=True, text=True, check=False, timeout=30)
        assert result.returncode == 0, f"{mode}: {result.stderr}"
