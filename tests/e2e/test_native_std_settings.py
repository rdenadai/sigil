"""Native behaviour of `std.system.settings`, the feature of docs/examples/02-intermediate/33-settings.sl."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from textwrap import dedent

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEAD = "import std.system.settings as settings\nfrom std.system.settings import Secret, Settings\n\n"
SYSTEM = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}

FILE_READER = f"""{HEAD}
@derive(Settings)
record App:
    a: Option[string]
    b: Option[string]

fn main() -> None:
    match settings.load[App]():
        Ok(app) => print(`<{{app.a ?? 'unset'}}><{{app.b ?? 'unset'}}>`)
        Err(error) => print(error.message)
"""

TYPES = f"""import std.formats.json as json
from std.formats.json import ToJson
{HEAD}
type Port = int32 where value in 1..65536
type Name = string where value.len() < 6

enum Level:
    Info
    Debug

@derive(Settings, ToJson)
record App:
    text: string
    small: byte
    tiny: int8
    whole: int32
    large: int64
    short: float32
    real: float64
    flag: bool
    port: Port
    name: Option[Name]
    items: list[string]
    ports: list[Port]
    few: list[int64]
    token: Secret
    tokens: list[Secret]
    spare: Option[Secret]
    more: Option[list[bool]]
    fallback: string = 'default'
    count: Option[int32] = 7
    level: Level = Level.Info
    levels: list[Level] = []

fn main() -> int32:
    match settings.load[App](env_file=''):
        Ok(app) => print(`{{app}} {{app.token}} {{[app.token]}} {{json.dump(app)}} {{app == app}} {{app.token.reveal().len()}}`)
        Err(error) => print(error.message)
    return 0
"""
GOOD = {
    "TEXT": " as it is, x ",
    "SMALL": "255",
    "TINY": "-128",
    "WHOLE": "-2147483648",
    "LARGE": "9223372036854775807",
    "SHORT": "0.5",
    "REAL": "-15e-1",
    "FLAG": "1",
    "PORT": "80",
    "ITEMS": "a.com, b.com",
    "PORTS": "1,65535",
    "FEW": "",
    "TOKEN": "hunter2",
    "TOKENS": "hunter2,hunter2",
}


@pytest.fixture(scope="module")
def file_reader(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, ...]:
    return tuple(binaries(tmp_path_factory.mktemp("file"), FILE_READER))


@pytest.fixture(scope="module")
def types(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, ...]:
    return tuple(binaries(tmp_path_factory.mktemp("types"), TYPES))


def run_both(built: tuple[Path, ...], folder: Path, **variables: str) -> str:
    """Run both builds in a folder with these variables only; both print the same."""
    plain, checked = built
    result = subprocess.run(
        [plain], cwd=folder, env=SYSTEM | variables, capture_output=True, text=True, timeout=30, check=False
    )
    assert (result.returncode, result.stderr) == (0, "")
    sanitized = run_asan_binary(checked, env=SYSTEM | variables, cwd=folder)
    assert (sanitized.returncode, sanitized.stdout) == (0, result.stdout), sanitized.stderr
    return result.stdout


# The values are those that python-dotenv reads, but for the errors: it warns and goes on.
@pytest.mark.parametrize(
    ("text", "printed"),
    [
        ("", "<unset><unset>"),
        ("# comment\n\n   # another\nA=1\n", "<1><unset>"),
        ("A=1\r\nB=2\r\n", "<1><2>"),
        ("\ufeffA=1", "<1><unset>"),
        ("export A=1 # c\nexport  B = 2 ", "<1><2>"),
        ("A=Ana Maria\nB=a#b # c", "<Ana Maria><a#b>"),
        ("A=\nB= # c", "<><>"),
        ("A=x=y&z=1\nB=$A ${A}", "<x=y&z=1><$A ${A}>"),
        ("A='as it is: $x \\n #' # c\nB=''", "<as it is: $x \\n #><>"),
        ('A="two\\nlines"\nB="\\t\\"\\\\ # ação"', '<two\nlines><\t"\\ # ação>'),
        ('A=it\'s "so"\nB=1\nB=2', '<it\'s "so"><2>'),
        ("other_NAME_2=x\nA=1", "<1><unset>"),
        ("A=1\nB", ".env, line 2: expected NAME=value"),
        ("\n\nA B=hunter2", ".env, line 3: expected NAME=value"),
        ("=hunter2", ".env, line 1: expected NAME=value"),
        ("2A=hunter2", ".env, line 1: expected NAME=value"),
        ("A='hunter2", ".env, line 1: the quote ' has no end"),
        ('A="hunter2\\"', '.env, line 1: the quote " has no end'),
        ('A="hunter2\\d"', '.env, line 1: inside "..." the escapes are \\n, \\t, \\", and \\\\'),
        ("A='a'hunter2", ".env, line 1: expected nothing after the quotes but a comment"),
    ],
)
def test_the_file(file_reader: tuple[Path, ...], tmp_path: Path, text: str, printed: str) -> None:
    (tmp_path / ".env").write_bytes(text.encode())
    assert run_both(file_reader, tmp_path) == f"{printed}\n"


def test_a_file_that_nobody_can_read(file_reader: tuple[Path, ...], tmp_path: Path) -> None:
    assert run_both(file_reader, tmp_path) == "<unset><unset>\n"
    (tmp_path / ".env").write_bytes(b"A=hunter2\xff")
    assert "UTF-8" in (output := run_both(file_reader, tmp_path)) and "hunter2" not in output
    (tmp_path / ".env").unlink()
    (tmp_path / ".env").mkdir()
    assert "directory" in run_both(file_reader, tmp_path)


def test_the_environment_wins(file_reader: tuple[Path, ...], tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("A=file\nB=file\n")
    assert run_both(file_reader, tmp_path, A="") == "<><file>\n"


def test_every_type(types: tuple[Path, ...], tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("TEXT=no file is read\n")
    fields = (
        "text:  as it is, x , small: 255, tiny: -128, whole: -2147483648, large: 9223372036854775807, short: 0.5, "
        "real: -1.5, flag: true, port: 80, name: None, items: [a.com, b.com], ports: [1, 65535], few: [], "
        "token: ***, tokens: [***, ***], spare: None, more: None, fallback: default, count: 7, level: Info, levels: []"
    )
    output = run_both(types, tmp_path, **GOOD)
    assert output.startswith(f"App {{ {fields} }} *** [***] Ok({{")
    assert output.endswith(" true 7\n") and '"token":"***","tokens":["***","***"],"spare":null' in output
    assert "hunter2" not in output
    more = run_both(
        types,
        tmp_path,
        **GOOD,
        NAME="Ana",
        SPARE="hunter2",
        MORE="true,0",
        FALLBACK="",
        COUNT="-1",
        LEVEL="Debug",
        LEVELS="Info, Debug",
    )
    assert (
        "name: Ana," in more
        and "spare: ***, more: [true, false], fallback: , count: -1, level: Debug, levels: [Info, Debug] }" in more
    )


def test_every_mistake_at_once_and_no_value(types: tuple[Path, ...], tmp_path: Path) -> None:
    wrong = dict.fromkeys((*GOOD, "NAME", "SPARE", "MORE", "COUNT", "LEVEL", "LEVELS"), "hunter2")
    del wrong["TOKEN"]
    assert run_both(types, tmp_path, **wrong, TOKENN="hunter2", UNLIKE="hunter2") == (
        "16 settings are wrong\n"
        "  SMALL: expected a byte\n"
        "  TINY: expected an int8\n"
        "  WHOLE: expected an int32\n"
        "  LARGE: expected an int64\n"
        "  SHORT: expected a float32\n"
        "  REAL: expected a float64\n"
        "  FLAG: expected true, false, 1, or 0\n"
        "  PORT: expected an int32\n"
        "  NAME: requires value.len() < 6\n"
        "  PORTS: expected an int32\n"
        "  FEW: expected an int64\n"
        "  TOKEN is missing\n"
        "  TOKENN in the environment: did you mean TOKEN?\n"
        "  MORE: expected true, false, 1, or 0\n"
        "  COUNT: expected an int32\n"
        "  LEVEL: expected one of 'Info', 'Debug'\n"
        "  LEVELS: expected one of 'Info', 'Debug'\n"
    )
    out_of_range = GOOD | {"SMALL": "256", "TINY": "128", "WHOLE": "2147483648", "PORT": "0", "FEW": "1,,3"}
    assert run_both(types, tmp_path, **out_of_range) == (
        "5 settings are wrong\n  SMALL: expected a byte\n  TINY: expected an int8\n  WHOLE: expected an int32\n"
        "  PORT: requires value in 1..65536\n  FEW: expected an int64\n"
    )
    assert run_both(types, tmp_path, **{**GOOD, "FLAG": "yes"}).startswith("1 setting is wrong\n")


def test_a_wrong_setting_ends_the_program_with_the_message(tmp_path: Path) -> None:
    source = f"""{HEAD}
    @derive(Settings)
    record App:
        sigil_test_port: int32

    fn main() -> Result[None, Error]:
        let app = try settings.load[App](env_file='')
        print(app)
        return Ok(None)
    """.replace("\n    ", "\n")
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stderr) == (1, "error: 1 setting is wrong\n  SIGIL_TEST_PORT is missing\n")


def test_an_async_program_loads_before_main(tmp_path: Path) -> None:
    source = f"""import std.files.io as io
import std.chrono.time as time
{HEAD}
@derive(Settings)
record App:
    a: string

let loaded = settings.load[App]()

async fn main() -> Result[None, Error]:
    let app = try loaded
    await time.sleep(time.milliseconds(0))
    print(app)
    return Ok(None)
"""
    (tmp_path / ".env").write_text("A=file")
    assert run_both(tuple(binaries(tmp_path, source)), tmp_path) == "App { a: file }\n"


def test_the_record_and_its_conditions_come_from_another_module(tmp_path: Path) -> None:
    (tmp_path / "config.sl").write_text(
        "module config\nfrom std.system.settings import Secret, Settings\n\ntype Port = int32 where value > 0\n\n"
        "fn spare() -> Port:\n    return 81\n\n"
        "@derive(Settings)\nexport record App:\n"
        "    low: Port = 80\n    high: Port = spare()\n    token: Secret = Secret('dev')\n    invariant low <= high\n"
    )
    source = """
    import std.system.settings as settings
    from config import App

    fn show(prefix: string) -> None:
        match settings.load[App](env_file='', prefix=prefix):
            Ok(app) => print(`{app} {app.token.reveal()}`)
            Err(error) => print(error.message)

    fn main() -> int32:
        show('')
        show('SHOP_')
        return 0
    """
    built = tuple(binaries(tmp_path, dedent(source)))
    assert run_both(built, tmp_path, SHOP_LOW="90") == (
        "App { low: 80, high: 81, token: *** } dev\nApp breaks its invariant low <= high\n"
    )
