"""Builtin methods in effects, for docs/examples/02-intermediate/08a-collection-operations.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]

PRELUDE = """effect Ask:
    fn ask(value: int32) -> int32:
        ...

record Box:
    items: list[string]

fn text(n: int32) -> string:
    return `t{n}`

fn once() -> int32 & {Ask}:
    return perform Ask.ask(4)

fn twice() -> int32 & {Ask}:
    return (perform Ask.ask(4)) + perform Ask.ask(5)

"""


def _clause(*lines: str) -> str:
    body = "\n".join(f"            {line}" for line in lines)
    return f"""{PRELUDE}fn main() -> None:
    let names: list[string] = [text(1)]
    let scores: map[string, string] = {{'k': text(2)}}
    let seen: set[int32] = {{4}}
    let maybe: Option[list[string]] = [text(3)]
    let box = Box {{ items: [text(6)] }}
    let result: int32 = handle WORK():
        effect Ask.ask(v):
{body}
    print(result)
"""


@pytest.mark.parametrize(("work", "result"), [("once", "4"), ("twice", "9")])
@pytest.mark.parametrize(
    ("lines", "printed"),
    [
        pytest.param(
            ("let name = names.get(0)", "let score = scores.get('x', text(v))", "print(name)", "return resume v"),
            "t1\n",
            id="bound_results",
        ),
        pytest.param(
            ("names.get(0)", "scores.get('k', 'none')", "box.items.get(0)", "maybe?.get(0)", "return resume v"),
            "",
            id="discarded_results",
        ),
        pytest.param(
            ("scores.set('k', text(7))", "maybe?.append(text(8))", "print(scores.get('k', ''))", "return resume v"),
            "t7\n",
            id="mutation",
        ),
        pytest.param(
            (
                "names.insert(0, text(9))",
                "names.sort()",
                "names.set(1, text(v))",
                "print(names.pop() ?? 'none')",
                "names.remove(0)",
                "names.append(text(1))",
                "names.pop()",
                "names.append(text(1))",
                "return resume v",
            ),
            "tV\n",
            id="list_methods",
        ),
        pytest.param(
            ("print(seen.add(v))", "seen.remove(v)", "seen.clear()", "seen.add(4)", "return resume v"),
            "FIRST\n",
            id="set_methods",
        ),
        pytest.param(
            (
                "scores.remove('x')",
                "let score = scores.remove('k') ?? text(v)",
                "scores.keys()",
                "print(scores.keys())",
                "scores.clear()",
                "scores.set('k', score)",
                "print(scores.values())",
                "return resume v",
            ),
            "[]\n[t2]\n",
            id="map_methods",
        ),
        pytest.param(
            (
                "let padded = ` {text(v)},{v} `",
                "let parts = padded.trim().split(',')",
                "padded.trim()",
                "padded.split(',')",
                "if padded.contains(text(v)) and padded.starts_with(' '):",
                "    print(padded.join(parts))",
                "print(padded.replace(text(v), 'x').trim())",
                "print(padded.find(',') ?? -1)",
                "return resume v",
            ),
            "tV tV,V V\nx,V\n3\n",
            id="string_methods",
        ),
        pytest.param(
            (
                "if seen.contains(v) or v == 5:",
                "    print(names.len())",
                "print(maybe?.len() ?? 0)",
                "return resume v",
            ),
            "1\n1\n",
            id="conditions",
        ),
    ],
)
def test_clause_calls_builtin_methods(tmp_path, work: str, result: str, lines, printed: str) -> None:
    values = (4, 5) if work == "twice" else (4,)
    expected = (
        "".join(
            printed.replace("V", str(value)).replace("FIRST", "false" if value == 4 else "true") for value in values
        )
        + f"{result}\n"
    )
    run_asan(tmp_path, _clause(*lines).replace("WORK", work), expected)


def test_clause_calls_builtin_methods_after_resume(tmp_path) -> None:
    source = _clause(
        "let answer = resume v",
        "let score = scores.get('k', 'none')",
        "print(score)",
        "names.get(0)",
        "return answer",
    )
    run_asan(tmp_path, source.replace("WORK", "twice"), "t2\nt2\n9\n")


def test_effectful_function_calls_builtin_methods(tmp_path) -> None:
    run_asan(
        tmp_path,
        f"""{PRELUDE}fn work(names: list[string], scores: map[string, string]) -> int32 & {{Ask}}:
    let first = perform Ask.ask(1)
    names.append(text(first))
    scores.set(names.get(0), text(first))
    let second = perform Ask.ask(2)
    print(scores.get(names.get(0), 'none'))
    names.get(1)
    return second

fn main() -> None:
    let result: int32 = handle work([text(5)], {{'k': text(6)}}):
        effect Ask.ask(v) => resume v
    print(result)
""",
        "t1\n2\n",
    )


def test_effectful_function_changes_fields_and_optional_lists(tmp_path) -> None:
    run_asan(
        tmp_path,
        f"""{PRELUDE}class Store:
    items: list[string]

    fn new(items: list[string]):
        self.items = items

fn work(store: Store, names: list[string]) -> int32 & {{Ask}}:
    let maybe: Option[list[string]] = names
    let first = perform Ask.ask(1)
    store.items.append(text(first))
    store.items.remove(0)
    maybe?.append(text(first))
    let second = perform Ask.ask(2)
    maybe?.remove(0)
    maybe?.pop()
    print(store.items)
    print(names)
    return second

fn main() -> None:
    let result: int32 = handle work(Store([text(5)]), [text(6)]):
        effect Ask.ask(v) => resume v
    print(result)
""",
        "[t1]\n[]\n2\n",
    )


TEMPORARY_RECEIVERS = f"""{PRELUDE}class Store:
    items: list[string]

    fn new(items: list[string]):
        self.items = items

    fn size() -> int64:
        return self.items.len()

fn store(n: int32) -> Store:
    return Store([text(n)])

fn bound() -> int32 & {{Ask}}:
    let first = perform Ask.ask(1)
    BODY
    let second = perform Ask.ask(2)
    return second

fn main() -> None:
    let result: int32 = handle bound():
        effect Ask.ask(v):
            CLAUSE
            return resume v
    print(result)
"""


@pytest.mark.parametrize(
    ("receiver", "printed"),
    [
        pytest.param("store({}).size()", "1", id="class_method"),
        pytest.param("store({}).items.get(0)", "t{}", id="field"),
        pytest.param("Store([text({})]).items.len()", "1", id="constructor"),
    ],
)
def test_temporary_receivers_are_released_once(tmp_path, receiver: str, printed: str) -> None:
    source = TEMPORARY_RECEIVERS.replace("BODY", f"print({receiver.format('first')})").replace(
        "CLAUSE", f"let seen = {receiver.format('v')}\n            print(seen)"
    )
    values = (1, 1, 2)
    run_asan(tmp_path, source, "".join(printed.format(value) + "\n" for value in values) + "2\n")


def test_clause_changes_its_own_lists(tmp_path) -> None:
    source = _clause("let mine = [text(v)]", "mine.append(text(1))", "mine.remove(0)", "print(mine)", "return resume v")
    run_asan(tmp_path, source.replace("WORK", "twice"), "[t1]\n[t1]\n9\n")
