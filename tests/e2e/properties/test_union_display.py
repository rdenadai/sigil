"""Check counterexample rendering for both union layouts, including tags Sigil cannot construct.

Coverage program: docs/examples/02-intermediate/20b-property-tests.sl.
"""

import subprocess
from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, RUNTIME_ARCHIVE, _runtime_objects

pytestmark = [E2E_SKIP]

PROBE = """
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "testing/property.h"

static void display(shape_kind kind, uint32_t tag) {
    const shape none = {.kind = SHAPE_NONE}, boolean = {.kind = SHAPE_BOOL};
    const shape *members[] = {&none, &boolean};
    const uint64_t offsets[] = {4, 8};
    const shape type = {.kind = kind, .count = 2, .parts = members, .offsets = offsets};
    uint8_t value[9] = {[8] = 1};
    if (kind == SHAPE_NATIVE_UNION) memcpy(value, &tag, sizeof(tag));
    else value[0] = (uint8_t)tag;
    text_buffer text = {0};
    sigil_show(&type, value, &text);
    printf("%.*s\\n", (int)text.length, text.bytes);
    free(text.bytes);
}

int main(void) {
    display(SHAPE_UNION, 1);
    display(SHAPE_UNION, 2);
    display(SHAPE_NATIVE_UNION, 1);
    display(SHAPE_NATIVE_UNION, 2);
    display(SHAPE_NATIVE_UNION, 257);
    display(SHAPE_NATIVE_UNION, UINT32_MAX);
}
"""


def test_display_checks_the_whole_tag_before_selecting_a_member(tmp_path: Path) -> None:
    source = tmp_path / "display.c"
    source.write_text(PROBE)
    binary = tmp_path / "display"
    archive = _runtime_objects() / RUNTIME_ARCHIVE
    command = ["cc", "-Isrc/runtime", source, archive, "-lm", "-o", binary]
    subprocess.run(command, check=True, timeout=60)
    result = subprocess.run([binary], check=True, capture_output=True, text=True, timeout=10)
    assert result.stdout.splitlines() == [
        "true",
        "<invalid union tag 2>",
        "true",
        "<invalid union tag 2>",
        "<invalid union tag 257>",
        "<invalid union tag 4294967295>",
    ]
