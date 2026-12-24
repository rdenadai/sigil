"""Which values a loop, a pipeline, a spread, `reversed` and `in` accept, and the errors of the others."""

from pathlib import Path
from textwrap import dedent

import pytest

from tests.analyzer.purity.programs import errors
from tests.analyzer.test_core_protocols import analyze, failure

# Coverage: docs/examples/03-advanced/16h-iterable.sl

BAG = """
class Bag:
    pub fn iter(self) -> Iterator[int32]:
        yield 1
    pub fn reversed(self) -> Iterator[int32]:
        yield 1
    pub fn contains(self, value: int32) -> bool:
        return value == 1

"""
PLAIN = "\nclass Bag:\n    pub size: int32 = 1\n\n"
OTHER = """
class Bag:
    pub fn iter(self, start: int32 = 0) -> Iterator[int32]:
        yield start
    pub fn reversed(self) -> list[int32]:
        return []
    pub fn contains(self, value: int32, start: int32 = 0) -> bool:
        return true

"""
RESULT = "Result[None, PipelineError]"


def in_main(classes: str, statement: str, returns: str = RESULT) -> str:
    end = "    return Ok(None)\n" if returns == RESULT else ""
    return f"{dedent(classes)}\nfn main() -> {returns}:\n    let bag = Bag()\n    {statement}\n{end}"


OPERATIONS = [
    ("for value in bag:\n        print(value)", "iter", "E0300", "Value is not iterable"),
    ("print([...bag])", "iter", "E0300", "List spread requires a list or an iterable source"),
    ("print(to_list(bag))", "iter", "E0307", "to_list expects an iterable source"),
    ("print(bag |> take(1) |> to_list())", "iter", "E0307", "take expects an iterable source"),
    ("let cursor = iter(bag)", "iter", "E0307", "iter requires a variadic tuple, list, set, array, range, or string"),
    ("let cursor = reversed(bag)", "reversed", "E0307", "reversed does not support Bag"),
    ("print(1 in bag)", "contains", "E0300", "Cannot check membership of int32 in Bag"),
    ("print(1 not in bag)", "contains", "E0300", "Cannot check membership of int32 in Bag"),
]
SIGNATURES = {
    "iter": "fn iter(self) -> Iterator[T]",
    "reversed": "fn reversed(self) -> Iterator[T]",
    "contains": "fn contains(self, value: T) -> bool",
}


@pytest.mark.parametrize(("statement", "method", "code", "message"), OPERATIONS)
def test_an_object_needs_the_method(statement: str, method: str, code: str, message: str) -> None:
    analyze(in_main(BAG, statement))
    error = failure(in_main(PLAIN, statement))
    assert (error.code, error.message) == (code, message)
    assert error.help == f"Declare `{SIGNATURES[method]}` in 'Bag'"
    error = failure(in_main(OTHER, statement))
    assert (error.code, error.message) == (code, message)
    assert error.note == f"'Bag.{method}' does not have the signature that the built-in operation calls"
    assert error.help == f"Declare it as `{SIGNATURES[method]}`, or give the method another name"


@pytest.mark.parametrize(
    ("statement", "bound"),
    [
        ("for value in bag:\n        print(value)", "Iterable"),
        ("reversed(bag)", "Reversible"),
        ("print(1 in bag)", "Container"),
    ],
)
def test_a_type_parameter_needs_a_bound(statement: str, bound: str) -> None:
    source = f"fn use[T](bag: T) -> {RESULT}:\n    {statement}\n    return Ok(None)\n"
    error = failure(source)
    assert error.help == f"Give 'T' a bound such as [T: {bound}[int32]]"
    analyze(source.replace("[T]", f"[T: {bound}[int32]]"))


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("for value in bag:\n        print(value)", "Iterator loops require"),
        ("print([...bag])", "A spread of an iterator requires"),
        ("print([...iter([1])])", "A spread of an iterator requires"),
    ],
)
def test_an_iterator_that_fails_needs_a_result(statement: str, message: str) -> None:
    error = failure(in_main(BAG, statement, "None"))
    assert (error.code, error.message) == ("E0369", f"{message} a Result[..., PipelineError] return type")


def test_a_loop_over_an_object_is_not_for_finally() -> None:
    body = "try:\n        print(1)\n    finally:\n        for value in bag:\n            print(value)"
    assert failure(in_main(BAG, body)).code == "E0371"


@pytest.mark.parametrize(
    ("declaration", "clause", "problem"),
    [
        ("effect Ask:\n    fn ask() -> bool:\n        ...\n", " & {Ask}", "performs Ask"),
        ("", "", "finishes the object"),
    ],
)
def test_in_calls_only_a_plain_contains(declaration: str, clause: str, problem: str) -> None:
    mark = "" if clause else "    @finishes\n"
    bag = f"{declaration}\nclass Bag:\n{mark}    pub fn contains(self, value: int32) -> bool{clause}:\n        return true\n"
    error = failure(in_main(bag, "print(1 in bag)"))
    assert (error.code, error.message) == ("E0300", "Cannot check membership of int32 in Bag")
    assert error.note == f"'Bag.contains' {problem}, and `in` cannot"


def test_an_effect_of_iter_reaches_the_loop() -> None:
    source = in_main(
        "effect Ask:\n    fn ask() -> bool:\n        ...\n\nclass Bag:\n"
        "    pub fn iter(self) -> Iterator[int32] & {Ask}:\n        return iter([1])\n",
        "for value in bag:\n        print(value)",
    )
    assert failure(source).code == "E0375"


def test_a_matrix_says_what_to_iterate() -> None:
    source = """
    fn show(values: Matrix[float64]) -> None:
        for value in values:
            print(value)
    """
    assert failure(source).help == "Use `to_flat_list()` for its elements, or `to_rows()` for its rows"


BUILT_IN = {
    "[1]": {"Iterable", "Reversible", "Container", "Indexable", "Collection", "Sequence"},
    "![1]": {"Iterable", "Reversible", "Container", "Indexable", "Collection", "Sequence"},
    "row": {"Iterable", "Reversible", "Container", "Indexable", "Collection", "Sequence"},
    "{1}": {"Iterable", "Container", "Collection"},
    "0..3": {"Iterable", "Reversible"},
    "iter([1])": {"Iterable"},
    "{1: 'a'}": {"Container"},
    "'a'": set(),
    "(1, 2)": set(),
    "1": set(),
}


@pytest.mark.parametrize("protocol", ["Iterable", "Reversible", "Container", "Indexable", "Collection", "Sequence"])
@pytest.mark.parametrize("value", BUILT_IN)
def test_what_each_built_in_type_has(value: str, protocol: str) -> None:
    source = f"""
fn use[T: {protocol}[int32]](value: T) -> None:
    let done = true

fn main() -> None:
    let row: tuple[int32, ...] = (1, 2)
    use({value})
"""
    if protocol in BUILT_IN[value]:
        analyze(source)
    else:
        error = failure(source)
        assert error.code == "E0304" and error.message.endswith(f"does not conform to protocol '{protocol}'")


def test_text_and_maps_have_other_elements() -> None:
    analyze("""
    fn chars[T: Iterable[char] & Reversible[char] & Container[string]](value: T) -> None:
        let done = true

    fn entries[T: Iterable[Entry[string, int32]] & Container[string]](value: T) -> None:
        let done = true

    fn main() -> None:
        chars('a')
        entries({'a': 1})
    """)


def test_a_built_in_value_does_not_become_a_protocol_value() -> None:
    error = failure(
        "fn use(value: Sequence[int32]) -> None:\n    let done = true\n\nfn main() -> None:\n    use([1])\n"
    )
    assert error.code == "E0305"
    assert error.help == "Take the value with a type parameter: [T: Sequence[int32]]"


@pytest.mark.parametrize("argument", ["Bag()", "[1]", "{1}", "iter([1])"])
@pytest.mark.parametrize(
    "signature", ["[E, T: Iterable[E]](values: T, other: E)", "[E](values: Iterable[E], other: E)"]
)
def test_a_bound_gives_the_element_type(signature: str, argument: str) -> None:
    if signature.startswith("[E](") and argument != "Bag()":
        return
    use = f"fn use{signature} -> E:\n    return other\n"
    analyze(f"{BAG}{use}\nfn main() -> None:\n    let one: int32 = use({argument}, 1)\n")
    only = use.replace(", other: E) -> E:\n    return other", ") -> Option[E]:\n    return None")
    analyze(f"{BAG}{only}\nfn main() -> None:\n    let one: Option[int32] = use({argument})\n")
    assert failure(f"{BAG}{use}\nfn main() -> None:\n    let one = use({argument}, 'a')\n").code in {"E0304", "E0373"}


def test_a_type_without_the_bound_is_named() -> None:
    error = failure(
        "fn use[E, T: Iterable[E]](values: T) -> None:\n    let done = true\n\nfn main() -> None:\n    use(1)\n"
    )
    assert (error.code, error.message) == ("E0373", "Could not infer type parameter 'E'")
    assert error.note == "'E' comes from the bound `Iterable[E]` of 'T', and int32 does not satisfy it"


@pytest.mark.parametrize(
    ("statement", "called"),
    [
        ("for value in bag:\n        let last = value", "iter"),
        ("let items = [...bag]", "iter"),
        ("let items = try to_list(bag)", "iter"),
        ("let items = try to_list(reversed(bag))", "reversed"),
        ("let found = 1 in bag", "contains"),
    ],
)
def test_purity_follows_the_hidden_call(tmp_path: Path, statement: str, called: str) -> None:
    use = f"\npure fn use(bag: Bag) -> {RESULT}:\n    {statement}\n    return Ok(None)\n\nfn main() -> None:\n    let done = true\n"
    assert errors(tmp_path, BAG + use) == []
    loud = BAG.replace("\n        yield 1", "\n        print(1)\n        return iter([1])").replace(
        "        return value == 1", "        print(1)\n        return true"
    )
    ((code, _, message),) = errors(tmp_path, loud + use)
    assert (code, message) == ("E0390", f"'use' is declared pure but calls 'Bag.{called}', which prints")


def test_a_pure_function_can_read_a_new_iterator(tmp_path: Path) -> None:
    source = """
    pure fn last(values: list[int32]) -> Result[list[int32], PipelineError]:
        for value in reversed(values):
            return Ok([value, ...values.iter()])
        return to_list(reversed(values) |> take(1))

    pure fn has[T: Container[int32]](values: T) -> bool:
        return 1 in values

    fn main() -> None:
        print(has([1]))
    """
    assert errors(tmp_path, dedent(source)) == []


@pytest.mark.parametrize("read", ["[...pair]", "[...reversed(pair)]", "pair.iter()", "pair.reversed()", "iter(pair)"])
def test_the_complex_values_of_a_tuple_are_not_read_one_by_one(read: str) -> None:
    source = f"fn main() -> None:\n    let pair: tuple[complex, ...] = (1i, 2i)\n    let values = {read}\n"
    assert failure(source).code == "E0381"


def test_a_tuple_of_complex_values_is_not_iterable() -> None:
    source = """
    fn size[E, T: Iterable[E]](values: T) -> int32:
        return 1

    fn main() -> None:
        let pair: tuple[complex, ...] = (1i, 2i)
        print(size(pair))
    """
    error = failure(source)
    assert error.code == "E0373"
    assert error.note.endswith("tuple[complex, ...] does not satisfy it")
