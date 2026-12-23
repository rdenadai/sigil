"""Random class programs against a Python model, for docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.class_programs import program
from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize("several", [False, True], ids=["one_base", "several_bases"])
@pytest.mark.parametrize("seed", range(12))
def test_random_program_matches_its_model(tmp_path, seed: int, several: bool) -> None:
    files, expected = program(seed, several=several)
    main = files.pop("main.sl")
    for name, source in files.items():
        (tmp_path / name).write_text(source)

    run_with_asan(tmp_path, main, expected)
