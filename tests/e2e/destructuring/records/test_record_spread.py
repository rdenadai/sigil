"""Record spreads for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_record_spread_evaluates_in_order_and_last_value_wins(tmp_path):
    run_asan(
        tmp_path,
        """fn default_label() -> string:
    print(99)
    return 'default'
record Config:
    port: int32
    label: string = default_label()
fn number() -> int32:
    print(1)
    return 1
fn make() -> Config:
    print(2)
    return Config { port: 20, label: `label {3}` }
fn final_port() -> int32:
    print(4)
    return 40
fn main() -> None:
    let result = Config { port: number(), ...make(), port: final_port() }
    print(result.port)
    print(result.label)
""",
        "1\n2\n4\n40\nlabel 3\n",
    )


def test_record_spread_preserves_managed_fields_and_generic_type(tmp_path):
    run_asan(
        tmp_path,
        """record Box[T]:
    value: T
    items: list[string]
fn build() -> Box[string]:
    return Box[string] { value: `old {1}`, items: [`item {2}`] }
fn main() -> None:
    let source = build()
    let result = Box { value: `discarded {3}`, ...source, value: `new {4}` }
    print(result.value)
    print(result.items)
    print(source.value)
    let nested = Box[string] { ...Box[string] { ...result }, value: `nested {5}` }
    print(nested.value)
    print(nested.items)
""",
        "new 4\n[item 2]\nold 1\nnested 5\n[item 2]\n",
    )


def test_record_spread_supports_nested_record_and_tuple_fields(tmp_path):
    run_asan(
        tmp_path,
        """record Inner:
    text: string
record Outer:
    inner: Inner
    pair: tuple[string, string]
fn main() -> None:
    let source = Outer { inner: Inner { text: `inner {1}` }, pair: (`left {2}`, `right {3}`) }
    let copy = Outer { ...source, inner: Inner { text: `new {4}` } }
    let (left, right) = copy.pair
    print(copy.inner.text)
    print(left)
    print(right)
    print(source.inner.text)
""",
        "new 4\nleft 2\nright 3\ninner 1\n",
    )


def test_record_spread_in_generic_function(tmp_path):
    run_asan(
        tmp_path,
        """record Box[T]:
    value: T
fn replace[T](source: Box[T], value: T) -> Box[T]:
    return Box { ...source, value: value }
fn main() -> None:
    let source = Box[string] { value: `old {1}` }
    let result = replace(source, `new {2}`)
    print(source.value)
    print(result.value)
""",
        "old 1\nnew 2\n",
    )


def test_record_spread_temporary_can_be_destructured(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: string
    other: string
fn main() -> None:
    let Box { value, other } = Box { ...Box { value: `first {1}`, other: `second {2}` }, value: `new {3}` }
    print(value)
    print(other)
""",
        "new 3\nsecond 2\n",
    )


def test_record_spread_snapshots_overridden_collection_field(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    values: list[int32]
fn main() -> None:
    let source = [1]
    let base = Config { values: [9] }
    let result = Config { ...base, values: source }
    source.append(2)
    print(result.values)
    print(source)
""",
        "[1]\n[1, 2]\n",
    )


@pytest.mark.parametrize("source", ["Option[list[int32]]", "list[int32]"])
def test_record_spread_converts_optional_list_override(tmp_path, source):
    # docs/examples/02-intermediate/18-destructuring.sl: an override gets the declared storage.
    run_with_asan(
        tmp_path,
        f"""record Box:
    values: Option[list[int64]]
    count: int32

fn main() -> None:
    let fallback: list[int64] = [9]
    let source: {source} = [3, 4]
    let base = Box {{ values: None, count: 1 }}
    let copy = Box {{ ...base, values: source }}
    for number in copy.values ?? fallback:
        print(number)
    for number in base.values ?? fallback:
        print(number)
""",
        "3\n4\n9\n",
    )


def test_record_spread_converts_optional_tuple_with_managed_field(tmp_path):
    # docs/examples/02-intermediate/18-destructuring.sl: converted and borrowed fields keep their owners.
    run_with_asan(
        tmp_path,
        """record Box:
    pair: Option[tuple[string, list[int64]]]
    count: int32

fn main() -> None:
    let name: string = input()
    let values: list[int32] = [3, 4]
    let source: tuple[string, list[int32]] = (name, values)
    let base = Box { pair: None, count: 1 }
    let copy = Box { ...base, pair: source }
    let fallback: tuple[string, list[int64]] = ('none', [9])
    let (label, numbers) = copy.pair ?? fallback
    print(label)
    for number in numbers:
        print(number)
    print(name)
""",
        "owned\n3\n4\nowned\n",
        input_data="owned\n",
    )
