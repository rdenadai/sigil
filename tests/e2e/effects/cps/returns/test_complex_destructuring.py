"""Complex handler destructuring for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("terminal", ["return first", "abort first"])
@pytest.mark.parametrize("branch", ["direct", "conditional"])
def test_complex_handler_destructuring_drops_collection_leaves(tmp_path: Path, terminal: str, branch: str) -> None:
    body = [
        "let first = resume (complex(1.0, 2.0), [text])",
        "let (number, labels) = first",
        "print(labels)",
        terminal,
    ]
    if branch == "conditional":
        body = ["if true:", *["    " + line for line in body], "else:", "    abort (complex(0.0, 0.0), [text])"]
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, list[string]]:
        ...
fn choose() -> tuple[complex, list[string]] & {Choice}:
    return perform Choice.pick()
fn main() -> None:
    let text = input()
    let (number, labels) = handle choose():
        effect Choice.pick():
            BODY
    print(number)
    print(labels)
""".replace("BODY", "\n            ".join(body)),
        "[owned]\n1+2i\n[owned]\n",
        input_data="owned\n",
    )
