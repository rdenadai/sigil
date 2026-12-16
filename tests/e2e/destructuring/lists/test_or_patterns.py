"""List OR patterns for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_list_or_pattern_selects_all_bindings_from_same_alternative(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[string] = ['left', 'one', 'right', 'two']
    match values:
        ['wrong', first, 'right', second] or ['left', first, 'right', second] => print(`{first} {second}`)
        _ => print('missing')
""",
        "one two\n",
    )
