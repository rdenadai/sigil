"""List spreads for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_list_spread_evaluates_in_order_and_copies_managed_elements(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> list[string]:
    print(1)
    return [`first {2}`, `second {3}`]
fn last() -> string:
    print(4)
    return `last {5}`
fn main() -> None:
    let source = make()
    let combined = [...source, last(), ...make()]
    source.append(`later {6}`)
    print(combined)
    print(source)
""",
        "1\n4\n1\n[first 2, second 3, last 5, first 2, second 3]\n[first 2, second 3, later 6]\n",
    )


@pytest.mark.parametrize(
    ("kind", "values", "checks", "output"),
    [
        ("int32", "[7]", "", "true\n"),
        ("union[int32, string]", "[7, `item {number}`]", "print(expected.contains(target.get(1)))", "true\ntrue\n"),
    ],
)
def test_list_spread_converts_union_elements(tmp_path, kind, values, checks, output):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    let number = 7
    let source: list[{kind}] = {values}
    let target: list[union[bool, int32, string]] = [...source]
    let expected: set[union[bool, int32, string]] = {{7, 'item 7'}}
    print(expected.contains(target.get(0)))
    {checks}
""",
        output,
    )


def test_list_spread_converts_fixed_to_variadic_tuple_elements(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let fixed: list[tuple[string, string]] = [(`first {1}`, `second {2}`)]
    let entry: tuple[string, ...] = (`third {3}`, `fourth {4}`)
    let variable = [entry]
    let values = [...fixed, ...variable]
    let (first, ..._) = values.get(0)
    let (second, ..._) = values.get(1)
    print(first)
    print(second)
""",
        "first 1\nthird 3\n",
    )


def test_list_spread_supports_empty_bool_and_nested_lists(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let flags: list[bool] = []
    let combined = [true, ...flags, false]
    print(combined)
    let inner = [1, 2]
    let outer = [inner]
    let copied = [...outer]
    match copied:
        [head] => print(head)
        _ => print(0)
    match outer:
        [head] => print(head)
        _ => print(0)
""",
        "[true, false]\n[1, 2]\n[1, 2]\n",
    )


def test_list_spread_copies_before_later_side_effects(tmp_path):
    run_asan(
        tmp_path,
        """fn mutate(values: list[int32]) -> int32:
    values.append(3)
    return 9
fn main() -> None:
    let source = [1, 2]
    let result = [...source, mutate(source), ...source]
    print(result)
""",
        "[1, 2, 9, 1, 2, 3]\n",
    )


def test_list_spread_from_temporary_record_field(tmp_path):
    run_asan(
        tmp_path,
        """record Holder:
    items: list[string]
fn make() -> Holder:
    return Holder { items: [`item {1}`] }
fn main() -> None:
    let result = [...make().items]
    print(result)
""",
        "[item 1]\n",
    )


@pytest.mark.parametrize(
    ("element", "initial", "value", "read"),
    [
        pytest.param("list[int64]", "[9]", "source", "item", id="list"),
        pytest.param("list[int64]", "[9]", "make()", "item", id="temporary"),
        pytest.param("Option[list[int64]]", "None", "source", "item ?? fallback", id="option"),
    ],
)
def test_list_spread_converts_added_list_element(tmp_path, element, initial, value, read):
    # docs/examples/02-intermediate/18-destructuring.sl: an added element gets the declared storage.
    run_with_asan(
        tmp_path,
        f"""fn make() -> list[int32]:
    return [3, 4]

fn main() -> None:
    let fallback: list[int64] = [9]
    let source: list[int32] = make()
    let base: list[{element}] = [{initial}]
    let result: list[{element}] = [...base, {value}]
    source.append(5)
    for item in result:
        for number in {read}:
            print(number)
""",
        "9\n3\n4\n",
    )


@pytest.mark.parametrize(
    ("wrapper", "source", "unpack"),
    [
        pytest.param("{}", "entry", "let copy = item", id="record"),
        pytest.param("Option[{}]", "entry", "let copy = item ?? fallback", id="option"),
        pytest.param("tuple[{}, string]", "(entry, name)", "let (copy, label) = item", id="tuple"),
    ],
)
def test_list_spread_converts_generic_records(tmp_path, wrapper, source, unpack):
    # docs/examples/02-intermediate/18-destructuring.sl: record fields convert with their element.
    run_with_asan(
        tmp_path,
        f"""record Inner[T]:
    values: T
    name: string

fn main() -> None:
    let name: string = input()
    let values: list[int32] = [3, 4]
    let empty: list[int64] = []
    let entry: Inner[list[int32]] = Inner {{ values: values, name: name }}
    let fallback: Inner[list[int64]] = Inner {{ values: empty, name: 'none' }}
    let source: list[{wrapper.format("Inner[list[int32]]")}] = [{source}]
    let result: list[{wrapper.format("Inner[list[int64]]")}] = [...source]
    for item in result:
        {unpack}
        print(copy.name)
        for number in copy.values:
            print(number)
    print(len(source))
""",
        "owned\n3\n4\n1\n",
        input_data="owned\n",
    )
