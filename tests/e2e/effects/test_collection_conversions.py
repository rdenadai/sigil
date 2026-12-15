"""Implicit conversions for docs/examples/02-intermediate/08d-collection-conversions.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]

SHOW = """fn show(xs: list[int64]) -> int32:
    for x in xs:
        print(x)
    return 0

"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            f"""{SHOW}effect E:
    fn get() -> list[int64]:
        ...
    fn put(xs: list[int64]) -> int32:
        ...

fn go(a: list[int32]) -> int32 & {{E}}:
    let r: int32 = perform E.put(a)
    return r

fn main() -> None:
    let a: list[int32] = [3, 4]
    let r: int32 = handle go(a):
        effect E.put(xs):
            print(show(xs))
            return resume 7
        effect E.get():
            return resume [1]
    print(r)
""",
            "3\n4\n0\n7\n",
            id="perform_argument",
        ),
        pytest.param(
            f"""{SHOW}effect E:
    fn get() -> list[int64]:
        ...
    fn put(xs: list[int64]) -> int32:
        ...

fn go() -> int32 & {{E}}:
    let xs: list[int64] = perform E.get()
    return show(xs)

fn main() -> None:
    let a: list[int32] = [3, 4]
    let r: int32 = handle go():
        effect E.put(xs) => resume 7
        effect E.get():
            let one: int32 = resume a
            return resume a
    print(r)
""",
            "3\n4\n3\n4\n0\n",
            id="resume_value",
        ),
        pytest.param(
            f"""{SHOW}effect E:
    fn get() -> list[int64]:
        ...
    fn put(xs: list[int64]) -> int32:
        ...

fn go(a: list[int32]) -> int32 & {{E}}:
    let w: list[int64] = a
    let r: int32 = perform E.put(w)
    let v: list[int64] = a
    print(show(v))
    return r + show(w)

fn main() -> None:
    let a: list[int32] = [3, 4]
    let r: int32 = handle go(a):
        effect E.put(xs):
            let z: int32 = resume 1
            return resume 2
        effect E.get() => resume [1]
    print(r)
""",
            "3\n4\n0\n3\n4\n3\n4\n0\n3\n4\n2\n",
            id="across_suspension",
        ),
        pytest.param(
            f"""{SHOW}effect E:
    fn get() -> list[int64]:
        ...
    fn put(xs: list[int64]) -> int32:
        ...

fn go(a: list[int32]) -> list[int64] & {{E}}:
    let r: int32 = perform E.put(a)
    return a

fn main() -> None:
    let a: list[int32] = [3, 4]
    let r: list[int64] = handle go(a):
        effect E.put(xs) => resume 1
        effect E.get() => resume [1]
    print(show(r))
""",
            "3\n4\n0\n",
            id="function_result",
        ),
        pytest.param(
            f"""{SHOW}effect E:
    fn get() -> list[int64]:
        ...
    fn put(xs: list[int64]) -> int32:
        ...

fn go() -> list[int64] & {{E}}:
    return perform E.get()

fn main() -> None:
    let a: list[int32] = [3, 4]
    let r: list[int64] = handle go():
        effect E.put(xs) => resume 1
        effect E.get() => abort a
    print(show(r))
""",
            "3\n4\n0\n",
            id="abort_value",
        ),
    ],
)
def test_converted_containers_cross_effect_boundaries(tmp_path, source, expected):
    run_asan(tmp_path, source, expected)
