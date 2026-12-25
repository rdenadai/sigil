"""Types, derived records, and secrets of `std.system.settings`, the feature of docs/examples/02-intermediate/33-settings.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from tests.cli.std_modules import analyze

IMPORTS = "import std.system.settings as settings\nfrom std.system.settings import Secret, Settings, SettingsError\n\n"
MAIN = "fn main() -> None:\n    print(1)\n"


def errors(tmp_path: Path, source: str) -> str:
    """Return the messages, notes and helps of a program that does not pass the analysis."""
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return "\n".join(f"{error} {error.note} {error.help}" for error in caught.value.exceptions)  # type: ignore[attr-defined]


def record(*fields: str, head: str = "record Bad:") -> str:
    body = "".join(f"    {field}\n" for field in fields)
    return f"{IMPORTS}@derive(Settings)\n{head}\n{body}\n{MAIN}"


def test_the_signatures_are_the_documented_ones(tmp_path: Path) -> None:
    source = f"""{IMPORTS}@derive(Settings)
record App:
    token: Secret

fn use() -> Result[None, SettingsError]:
    let plain: Result[App, SettingsError] = settings.load[App]()
    let named: App = try settings.load[App]('a.env', prefix='A_')
    let text: string = named.token.reveal()
    return Ok(None)

{MAIN}"""
    analyze(tmp_path, source)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (record("deep: map[string, string]"), "The text of a setting does not become a value of type map"),
        (record("deep: list[list[int32]]"), "The text of a setting does not become a value of type list[list[int32]]"),
        (record("deep: list[Option[int32]]"), "The text of a setting does not become a value of type list[Option"),
        (record("deep: Option[Option[int32]]"), "The text of a setting does not become a value of type Option[Option"),
        (record("port = 80"), "Field 'Bad.port' needs a type, which decides what its text can have"),
        (record("port: T", head="record Bad[T]:"), "A record with type parameters cannot derive Settings"),
        (record("Red", head="enum Bad:"), "An enum cannot derive Settings"),
        (
            record("port: int32", "fn new(port: int32):\n        self.port = port", head="class Bad:"),
            "None Declare a record",
        ),
        (f"@derive(Settings)\nrecord Bad:\n    a: string\n\n{MAIN}", "`from std.system.settings import Settings`"),
        (
            f"{IMPORTS}record Plain:\n    a: string\n\nfn main() -> None:\n    print(settings.load[Plain]())\n",
            "Add `@derive(Settings)` to 'Plain'",
        ),
        (f"{IMPORTS}fn main() -> None:\n    print(settings.load[int32]())\n", "Settings are a record"),
        (f"{IMPORTS}fn main() -> None:\n    print(Secret('a').text)\n", "private"),
    ],
)
def test_what_cannot_be_settings(tmp_path: Path, source: str, message: str) -> None:
    assert message in errors(tmp_path, source)


def test_load_blocks_async_code(tmp_path: Path) -> None:
    source = (
        f"{IMPORTS}@derive(Settings)\nrecord App:\n    a: string\n\n"
        f"async fn use() -> None:\n    print(settings.load[App]())\n\n{MAIN}"
    )
    assert "Blocking" in errors(tmp_path, source)


def test_a_record_can_derive_every_form(tmp_path: Path) -> None:
    source = (
        f"{IMPORTS}from std.formats.json import FromJson, ToJson\nfrom std.data.sqlite import FromRow\n\n"
        "type Port = int32 where value > 0\n\n@derive(Settings, FromRow, FromJson, ToJson)\n"
        f"record Every:\n    port: Port\n    ratio: Option[float64]\n\n{MAIN}"
    )
    compile_module_graph(*analyze(tmp_path, source))
