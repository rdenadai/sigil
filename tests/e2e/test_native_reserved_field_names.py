"""Fields whose name is a reserved word. Coverage program: docs/examples/03-advanced/15-records.sl."""

from pathlib import Path

import pytest

from src.parser import ParserError
from tests.e2e.native_harness import E2E_SKIP, run_with_asan
from tests.e2e.test_native_reserved_method_names import WORDS

pytestmark = E2E_SKIP


def test_every_reserved_word_can_name_a_field(tmp_path: Path) -> None:
    """In a record, a class, a protocol and an enum; in a literal, a pattern, and a member."""
    fields = "".join(f"    {word}: int64\n" for word in WORDS)
    owned = "".join(f"    pub {word}: int64 = {n}\n" for n, word in enumerate(WORDS))
    values = ", ".join(f"{word}: {n}" for n, word in enumerate(WORDS))
    names = ", ".join(f"{word}: n{n}" for n, word in enumerate(WORDS))
    added = " + ".join(f"named.{word}" for word in WORDS)
    found = " + ".join(f"n{n}" for n in range(len(WORDS)))
    source = f"""
protocol Named:
{fields}
record Words:
{fields}
class Box:
{owned}
enum Kind:
    Known {{ {", ".join(f"{word}: int64" for word in WORDS)} }}
    Unknown

fn by_protocol(named: Named) -> int64:
    return {added}

fn main() -> None:
    let words = Words {{ {values} }}
    print(by_protocol(words))
    print(by_protocol(Box()))
    let Words {{ {names} }} = words
    print({found})
    print(match Kind.Known {{ {values} }}:
        Kind.Known {{ {names} }} => {found}
        Kind.Unknown => 0)
"""
    run_with_asan(tmp_path, source, f"{sum(range(len(WORDS)))}\n" * 4)


def test_fields_of_a_document(tmp_path: Path) -> None:
    source = """
from std.formats.json import FromJson, ToJson
import std.formats.json as json

@derive(FromJson, ToJson)
record Event:
    type: string
    from: int32 = 3
    match: Option[int32] = None

enum Shape:
    Circle { type: string, in: int32 }
    Dot

protocol Typed:
    type: string
    static: bool

class Box:
    pub type: string = ''
    pub static: bool = true
    pub: int32 = 4
    const class: string = 'c'
    fn new(type_name: string):
        self.type := type_name
    pub fn show(self) -> string:
        self.pub := self.pub + 1
        self.pub += 1
        return `{self.type} {self.class} {self.pub}`

fn typed(thing: Typed) -> string:
    return `{thing.type} {thing.static}`

fn main() -> Result[None, Error]:
    let event = try Event.from_json(try json.parse('{"type": "push", "from": 7}'))
    print(event)
    print(event.type)
    print(json.dump(event.to_json()))
    let changed = Event { ...event, type: 'pull' }
    print(changed == event)
    let Event { type: kind, from: start, match: _ } = changed
    print(`{kind} {start}`)
    let shape = Shape.Circle { type: 'c', in: 2 }
    print(match shape:
        Shape.Circle { type: k, in: 2 } => k
        _ => 'other')
    print(Box('b').show())
    print(typed(Box('t')))
    return Ok(None)
"""
    expected = (
        'Event { type: push, from: 7, match: None }\npush\nOk({"type":"push","from":7,"match":null})\nfalse\n'
        "pull 7\nc\nb c 6\nt true\n"
    )
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize(
    "source",
    [
        "record A:\n    type\n",
        "class A:\n    match = 3\n",
        "let type: int32 = 3\n",
        "fn f(type: int32) -> None:\n    print(1)\n",
        "fn f(a: A) -> None:\n    let A { type } = a\n",
    ],
)
def test_a_reserved_word_without_a_colon_is_no_field(parse, source: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        parse(source)
    assert all(isinstance(error, ParserError) for error in caught.value.exceptions)
