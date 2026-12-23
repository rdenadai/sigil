"""Arguments of super; coverage program: docs/examples/02-intermediate/11-classes.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """class Pair:
    pub a: int32
    pub b: int32
    fn new(a: int32, b: int32):
        self.a = a
        self.b = b

class Swapped(Pair):
    fn new(a: int32, b: int32):
        super(b, a)

fn main() -> None:
    let pair = Swapped(1, 2)
    print(pair.a)
    print(pair.b)
""",
            "2\n1\n",
            id="parameters_do_not_hide_the_callers_names",
        ),
        pytest.param(
            """class Named:
    pub name: string
    fn new(name: string):
        fn checked(text: string) -> string:
            return text
        self.name = checked(name)

class Child(Named):
    fn new():
        super(`c{1}`)

fn main() -> None:
    print(Child().name)
""",
            "c1\n",
            id="a_local_function_of_the_parent_returns",
        ),
        pytest.param(
            """class Store:
    pub values: list[int64]
    pub name: string
    fn new(values: list[int64], name: string):
        name := `{name}!`
        self.values = values
        self.name = name

class Named(Store):
    fn new(values: list[int32], n: int32):
        super(values=values, name=`a{n}`)

class Plain(Store):
    fn new(values: list[int32], name: string):
        super(values, name)

fn main() -> None:
    let values: list[int32] = [1]
    let named = Named(values, 1)
    print(named.values)
    print(named.name)
    let text = `b{2}`
    let plain = Plain(values, text)
    print(plain.name)
    print(text)
""",
            "[1]\na1!\nb2!\nb2\n",
            id="temporaries_are_released",
        ),
        pytest.param(
            """class Wide:
    pub value: int64
    pub option: Option[int64]
    fn new(value: int64, option: Option[int64]):
        self.value = value
        self.option = option

class Narrow(Wide):
    fn new(n: int32):
        super(n, n)

fn main() -> None:
    let narrow = Narrow(5)
    print(narrow.value)
    print(narrow.option ?? 0)
""",
            "5\n5\n",
            id="numbers_widen",
        ),
    ],
)
def test_parent_constructor_receives_its_own_arguments(tmp_path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)
