"""Variadic tuple rest coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_rest_only_pattern_binds_whole_variadic_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn words() -> tuple[string, ...]:
    return (`a{1}`, `b{2}`)
fn main() -> None:
    let (...whole,) = words()
    let (..._,) = words()
    print(whole)
    let target: tuple[string, ...] = ('old',)
    (...target,) := whole
    print(target)
    let (head, ...tail) = target
    print(head)
    print(tail ?? ('none',))
""",
        "(a1, b2)\n(a1, b2)\na1\n(b2,)\n",
    )


def test_rest_only_match_arm_binds_whole_variadic_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn label(values: tuple[string, ...], wide: bool) -> tuple[string, ...]:
    return match values:
        (...whole,) if wide => ('wide',)
        (...whole,) => whole
fn main() -> None:
    print(label((`v{1}`, 'w'), false))
    print(label((`v{2}`,), true))
""",
        "(v1, w)\n(wide,)\n",
    )
