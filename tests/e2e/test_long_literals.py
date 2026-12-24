"""Long literals, which a loop builds from constants (docs/examples/02-intermediate/08-collections.sl)."""

from collections.abc import Callable
from pathlib import Path

from tests.e2e.native_harness import run_with_asan

COUNT = 70
DECLARATIONS = """
record Row:
    name: string
    id: int32 = next()
    tag: Option[string] = None
    more: list[string] = ['d']

record Box[T]:
    item: T

enum Event:
    Key { code: string, weight: float64 }
    Batch { rows: map[string, int64] }
    Stop

let count: int32 = 0

fn next() -> int32:
    count += 1
    return count

"""
Shown = Callable[[int], str]


def _joined(part: Shown) -> str:
    return ", ".join(part(index) for index in range(COUNT))


# The type, the brackets, an element, and what the program prints for it.
FORMS: dict[str, tuple[str, str, Shown, Shown]] = {
    "strings": ("list[string]", "[]", lambda i: f"'s{i}é\\n'", lambda i: f"s{i}é\n"),
    "numbers": ("list[int64]", "[]", lambda i: f"{i * (-1) ** i}", lambda i: f"{i * (-1) ** i}"),
    "lowest": ("list[int64]", "[]", lambda i: f"{-(2**63) + i}", lambda i: f"{-(2**63) + i}"),
    "small numbers": ("set[int8]", "{}", lambda i: f"{i - 30}", lambda i: f"{i - 30}"),
    "bools": ("list[bool]", "[]", lambda i: str(i % 3 == 0).lower(), lambda i: str(i % 3 == 0).lower()),
    "floats": (
        "list[float64]",
        "[]",
        lambda i: f"-{i}.5" if i % 2 else f"{i}",
        lambda i: f"{-i - 0.5 if i % 2 else i}",
    ),
    "bytes": ("list[byte]", "[]", lambda i: f"b'\\x{i:02x}'", str),
    "chars": ("tuple[char, ...]", "()", lambda i: f"c'{chr(97 + i % 26)}'", lambda i: f"'{chr(97 + i % 26)}'"),
    "options": (
        "list[Option[string]]",
        "[]",
        lambda i: f"'s{i}'" if i % 3 else "None",
        lambda i: f"s{i}" if i % 3 else "None",
    ),
    "union": (
        "list[Union[int64, string]]",
        "[]",
        lambda i: f"'s{i}'" if i % 2 else f"{-i}",
        lambda i: f"s{i}" if i % 2 else f"{-i}",
    ),
    "tuples": ("list[tuple[string, int64]]", "[]", lambda i: f"('s{i}', {-i})", lambda i: f"(s{i}, {-i})"),
    "nested tuples": (
        "set[tuple[string, tuple[bool, string]]]",
        "{}",
        lambda i: f"('s{i}', (true, 'z'))",
        lambda i: f"(s{i}, (true, z))",
    ),
    "lists": ("tuple[list[string], ...]", "()", lambda i: f"['a{i}', 'b']", lambda i: f"[a{i}, b]"),
    "lists of each length": ("list[list[int64]]", "[]", lambda i: str([i] * (i % 4)), lambda i: str([i] * (i % 4))),
    "long lists": (
        "list[list[string]]",
        "[]",
        lambda i: f"[{_joined(lambda k: f"'{i}.{k}'")}]",
        lambda i: f"[{_joined(lambda k: f'{i}.{k}')}]",
    ),
    "records": (
        "list[Row]",
        "[]",
        lambda i: f"Row {{ name: 'n{i}' }}",
        lambda i: f"Row {{ name: n{i}, id: {i + 1}, tag: None, more: [d] }}",
    ),
    "generic records": (
        "list[Box[Option[string]]]",
        "[]",
        lambda i: f"Box {{ item: 'n{i}' }}",
        lambda i: f"Box {{ item: n{i} }}",
    ),
    "enum": (
        "list[Event]",
        "[]",
        lambda i: (
            f"Event.Key {{ code: 'k{i}', weight: {i}.5 }}",
            f"Event.Batch {{ rows: {{'b': {i}}} }}",
            "Event.Stop",
        )[i % 3],
        lambda i: (f"Key {{ code: k{i}, weight: {i}.5 }}", f"Batch {{ rows: {{b: {i}}} }}", "Stop")[i % 3],
    ),
    "map to numbers": ("map[string, int64]", "{}", lambda i: f"'k{i}': {i}", lambda i: f"k{i}: {i}"),
    "map to lists": ("map[int64, list[string]]", "{}", lambda i: f"{i}: ['v{i}']", lambda i: f"{i}: [v{i}]"),
    "array": (f"array[string, {COUNT}]", "![]", lambda i: f"'s{i}'", lambda i: f"s{i}"),
}


def test_a_long_literal_has_the_elements_in_order(tmp_path: Path) -> None:
    lines, expected = [], []
    for number, (kind, brackets, element, shown) in enumerate(FORMS.values()):
        literal = f"{brackets[:-1]}{_joined(element)}{brackets[-1]}"
        lines.append(f"    let v{number}: {kind} = {literal}\n    print(v{number})\n")
        opening, closing = brackets[-2:]
        expected.append(f"{opening}{_joined(shown)}{closing}\n")
    run_with_asan(tmp_path, f"{DECLARATIONS}fn main() -> None:\n{''.join(lines)}", "".join(expected))


def test_a_long_literal_in_each_kind_of_code(tmp_path: Path) -> None:
    words = f"[{_joined(lambda i: f"'s{i}'")}]"
    source = f"""const WORDS: list[string] = {words}
const TABLE = comptime table()

fn table() -> list[tuple[Option[string], list[int32], map[int32, bool]]]:
    let rows: list[tuple[Option[string], list[int32], map[int32, bool]]] = []
    for i in 0..{COUNT}:
        rows.append((i % 2 == 0 ? string(i) : None, i % 3 == 0 ? [] : [i, 7], {{i: true}}))
    return rows

class Base:
    words: list[string] = {words}

    fn size(more: list[string] = {words}) -> int64:
        self.words := {words}
        return len(self.words) + len(more)

class Sub(Base):
    known: map[string, bool] = {{{_joined(lambda i: f"'k{i}': true")}}}

effect Log:
    fn add(text: string) -> int64:
        ...

fn logged() -> int64 & {{Log}}:
    let texts = {words}
    let first = perform Log.add(texts.get(3))
    let others = {words}
    return first + perform Log.add(others.get(4))

fn pair[T](value: T) -> list[tuple[string, list[T]]]:
    let rows: list[tuple[string, list[T]]] = [{_joined(lambda i: f"('g{i}', [])")}]
    rows.append(('last', [value]))
    return rows

async fn wait(n: int64) -> int64:
    return n

async fn slow() -> int64:
    let first = {words}
    let n = await wait(len(first))
    return n + len({words})

async fn main() -> None:
    print(len(WORDS))
    print(TABLE == table())
    let item = Sub()
    print(item.size())
    print(len(item.known))
    let total = handle logged():
        effect Log.add(text) => resume len(text)
    print(total)
    print(pair(1).get({COUNT}))
    print(pair('z').get({COUNT}))
    print(await slow())
    let kept: list[list[string]] = []
    for i in 0..200:
        kept.append({words})
        kept.get(int64(i)).append('own')
    print(len(kept.get(199)))
    let make = lambda n: int32 -> list[string] => {words}
    print(make(1).get({COUNT - 1}))
"""
    run_with_asan(tmp_path, source, f"70\ntrue\n140\n70\n4\n(last, [1])\n(last, [z])\n140\n71\ns{COUNT - 1}\n")
