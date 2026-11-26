"""Collection conversion coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_assignment_converts_list_element_layout(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[int32] = [1, 2]
    let target: list[float32] = [0.0]
    (target,) := (source,)
    print(target.get(0) == 1.0)
""",
        "true\n",
    )


def test_assignment_converts_list_element_layout_inside_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: tuple[list[int32]] = ([1],)
    let target: tuple[list[float32]] = ([0.0],)
    (target,) := (source,)
    let (values,) = target
    print(values.get(0) == 1.0)
""",
        "true\n",
    )


@pytest.mark.parametrize(
    ("source", "target", "check"),
    [
        (
            "let source: map[int32, int32] = {1: 1}",
            "let target: map[int32, float32] = {1: 0.0}",
            "target.get(1, 0.0) == 1.0",
        ),
        ("let source: set[int32] = {1}", "let target: set[float32] = {0.0}", "target.contains(1.0)"),
        ("let source: array[int32, 1] = ![1]", "let target: array[float32, 1] = ![0.0]", "target.get(0) == 1.0"),
    ],
)
def test_assignment_converts_map_and_set_layout(tmp_path, source, target, check):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    {source}
    {target}
    (target,) := (source,)
    print({check})
""",
        "true\n",
    )


def test_assignment_converts_map_fixed_to_variadic_tuple(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source = {1: (3, 4)}
    let target: map[int32, tuple[int32, ...]] = {}
    (target,) := (source,)
    let (head, ...tail) = target.get(1, (9,))
    print(head)
""",
        "3\n",
    )


def test_assignment_converts_variadic_tuple_elements_in_map(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let item: tuple[int32, ...] = (1,)
    let source = {1: item}
    let target: map[int32, tuple[float32, ...]] = {}
    (target,) := (source,)
    let (head, ..._) = target.get(1, (0.0,))
    print(head == 1.0)
""",
        "true\n",
    )


def test_assignment_fixed_to_variadic_converts_map_element(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source = ({1: 1},)
    let target: tuple[map[int32, float32], ...] = ({1: 0.0},)
    (target,) := (source,)
    let (first, ..._) = target
    print(first.get(1, 0.0) == 1.0)
""",
        "true\n",
    )
