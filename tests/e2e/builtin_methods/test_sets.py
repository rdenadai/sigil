"""Set methods, for docs/examples/02-intermediate/08f-set-methods.sl."""

import pytest

from tests.e2e.builtin_methods.programs import iterating_program, main_program
from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize(
    ("element", "make"),
    [
        pytest.param("string", "text({})", id="string"),
        pytest.param("Entry", "entry({})", id="record"),
        pytest.param("tuple[string, int32]", "(text({}), 1)", id="tuple"),
        pytest.param("Option[string]", "maybe({})", id="option"),
        pytest.param("int32", "{}", id="scalar"),
    ],
)
def test_methods_report_changes_and_own_each_element_once(tmp_path, element: str, make: str) -> None:
    one, two, three = (make.format(n) for n in (1, 2, 3))
    run_asan(
        tmp_path,
        main_program(
            f"let values: set[{element}] = {{{one}, {two}}}",
            f"let kept = {three}",
            "print(values.add(kept))",
            "print(values.add(kept))",
            f"print(values.add({one}))",
            f"print(values.remove({one}))",
            f"print(values.remove(value={one}))",
            "print(values.len())",
            "values.remove(kept)",
            "values.add(kept)",
            "values.clear()",
            "print(values.contains(kept))",
            "values.add(kept)",
            "print(values.contains(kept))",
            "print(values.len())",
        ),
        "true\nfalse\nfalse\ntrue\nfalse\n2\nfalse\ntrue\n1\n",
    )


def test_changes_keep_insertion_order(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let values: set[int32] = {5, 1, 4}",
            "values.add(2)",
            "values.remove(1)",
            "values.add(5)",
            "values.add(1)",
            "print(values)",
            "for i in 0..100:",
            "    values.add(i)",
            "for i in 0..100:",
            "    if i != 4 and i != 50:",
            "        values.remove(i)",
            "print(values)",
        ),
        "{5, 4, 2, 1}\n{4, 50}\n",
    )


def test_receivers_and_arguments(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let maybe: Option[set[string]] = {text(1)}",
            "print(maybe?.add(text(2)) ?? false)",
            "print(maybe?.remove(text(1)) ?? false)",
            "maybe?.clear()",
            "print(maybe?.len() ?? -1)",
            "let wide: set[int64] = {1}",
            "let small: int32 = 2",
            "print(wide.add(small))",
            "let pair: tuple[int64] = (2,)",
            "print(wide.remove(...pair))",
        ),
        "true\ntrue\n0\ntrue\ntrue\n",
    )


@pytest.mark.parametrize("call", ["add(1)", "add(2)", "remove(1)", "remove(2)", "clear()"])
def test_frozen_sets_trap(tmp_path, call: str) -> None:
    result = run_program(
        tmp_path,
        main_program(
            "let frozen: tuple[set[int32], int32] = ({1}, 1)",
            "let (values, _) = frozen",
            f"values.{call}",
            "print('unreachable')",
        ),
    )

    assert result.returncode != 0
    assert "unreachable" not in result.stdout


ITERATED = ["let empty: set[int32] = {}", "let values: set[int32] = {1, 2}"]


@pytest.mark.parametrize("line", ["values.add(1)", "values.remove(3)", "empty.clear()"])
def test_calls_without_effect_keep_iterators_valid(tmp_path, line: str) -> None:
    result = run_program(tmp_path, iterating_program(ITERATED, line))

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("line", ["values.add(3)", "values.remove(1)", "values.clear()"])
def test_changes_invalidate_iterators(tmp_path, line: str) -> None:
    result = run_program(tmp_path, iterating_program(ITERATED, line))

    assert result.returncode != 0
    assert "source_mutated" in result.stderr
