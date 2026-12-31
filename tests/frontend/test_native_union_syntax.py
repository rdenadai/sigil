"""`A | B` in a type is `Union[A, B]` (SEP-119). See docs/examples/03-advanced/15j-union-syntax.sl."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.native_check import run_check


def diagnostics(binary: Path, folder: Path, source: str) -> list[dict[str, object]]:
    (folder / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(binary, folder, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["diagnostics"]


def invoke(binary: Path, folder: Path, *args: str, data: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [binary, *args], cwd=folder, input=data, capture_output=True, text=True, check=False, timeout=120
    )


def object_bytes(binary: Path, folder: Path, source: str) -> bytes:
    folder.mkdir()
    (folder / "main.sl").write_text(source, encoding="utf-8")
    result = invoke(binary, folder, "compile-object", "main.sl", "main.o")
    assert result.returncode == 0, result.stdout + result.stderr
    return (folder / "main.o").read_bytes()


# The object records positions, so the tests pad the shorter spelling to the width of the longer one.
POSITIONS = """record Held:
    value: {pair} = ''
    nested: map[string, list[{pair}]] = {{}}
enum Shape:
    One {{ item: {pair} }}
    Two
type Alias = {pair}
fn pick[T](value: T) -> T:
    return value
fn keep(value: {pair}) -> {pair}:
    return value
fn main() -> None:
    let first_one: {pair} = keep(int32(1))
    let many: list[{pair}] = [first_one, 'two']
    let held = Held {{ value: 'x' }}
    let chosen: Alias = pick[{pair}](held.value)
    let call: Callable[{pair}, {pair}] = keep
    for item in many:
        print(match item:
            n: int32 => `{{n}}`
            s: string => call(s) is string ? s : ''
        )
    print(chosen is string)
    let _ = Shape.One {{ item: chosen }}
"""


def test_both_spellings_give_the_same_object(native_codegen: Path, tmp_path: Path) -> None:
    pair = "Union[int32, string]"
    short = POSITIONS.format(pair="int32 | string".ljust(len(pair)))
    long = POSITIONS.format(pair=pair)
    assert object_bytes(native_codegen, tmp_path / "short", short) == object_bytes(
        native_codegen, tmp_path / "long", long
    )


def members(count: int) -> list[str]:
    return [f"R{index}" for index in range(count)]


@pytest.mark.parametrize("count", [2, 8, 64])
def test_a_chain_has_the_layout_of_the_bracket_form(native_codegen: Path, tmp_path: Path, count: int) -> None:
    records = "".join(f"record {name}:\n    value: int32 = 0\n" for name in members(count))
    body = (
        records + "fn keep(value: {kind}) -> {kind}:\n    return value\nfn main() -> None:\n    let _ = keep(R0 {{}})\n"
    )
    kind = f"Union[{', '.join(members(count))}]"
    short = body.format(kind=" | ".join(members(count)).ljust(len(kind)))
    long = body.format(kind=kind)
    assert object_bytes(native_codegen, tmp_path / "short", short) == object_bytes(
        native_codegen, tmp_path / "long", long
    )


@pytest.mark.parametrize(
    "body",
    [
        "let x: {pair} = true",
        "let x: {pair} = 1.5",
        "fn f(v: {pair}) -> string:\n    return match v:\n        s: string => s",
        "fn f(v: {pair}) -> None:\n    let n: int32 = v",
        "let x: int32 | Union[string, Missing] = 1",
        "let x: list[int32] | None = []",
    ],
)
def test_diagnostics_match_the_bracket_form(native_check_binary: Path, tmp_path: Path, body: str) -> None:
    def report(source: str) -> list[tuple[object, ...]]:
        found = diagnostics(native_check_binary, tmp_path, source + "\n")
        return [(issue["code"], issue["message"], issue["line"]) for issue in found]

    short = body.format(pair="int32 | string")
    long = body.format(pair="Union[int32, string]")
    if "Missing" in body:
        long = "let x: Union[int32, Union[string, Missing]] = 1"
    if "| None" in body:
        long = "let x: Union[list[int32], None] = []"
    expected = report(long)
    assert expected
    assert report(short) == expected


def test_an_unknown_member_is_reported_at_its_name(native_check_binary: Path, tmp_path: Path) -> None:
    source = "let x: int32 | Missing = 1\n"
    (issue,) = diagnostics(native_check_binary, tmp_path, source)
    assert (issue["line"], issue["column"]) == (1, source.index("Missing") + 1), issue


@pytest.mark.parametrize(
    ("source", "message", "at"),
    [
        ("let x: int32 | = 1", "Expected a type after '|'", "="),
        ("let x: int32 | | string = 1", "Expected a type after '|'", "| string"),
        ("let x: | int32 = 1", "Expected a type before '|'", "|"),
        ("let x: list[int32 |] = []", "Expected a type after '|'", "]"),
        ("let x: list[| int32] = []", "Expected a type before '|'", "|"),
        ("let x: map[string |, int32] = {{}}", "Expected a type after '|'", ", "),
        ("fn f(a: int32 |) -> None:\n    pass", "Expected a type after '|'", ")"),
        ("fn f() -> int32 |:\n    pass", "Expected a type after '|'", ":"),
    ],
)
def test_a_malformed_bar(native_check_binary: Path, tmp_path: Path, source: str, message: str, at: str) -> None:
    source = source.replace("{{}}", "{}")
    # The next declaration is read, and its own error is the second one.
    found = diagnostics(native_check_binary, tmp_path, source + "\nlet after: = 1\n")
    first = source.splitlines()[0]
    assert (found[0]["message"], found[0]["line"], found[0]["column"]) == (message, 1, first.index(at) + 1), found
    assert [issue["line"] for issue in found[1:]] == [len(source.splitlines()) + 1], found


@pytest.mark.parametrize(
    "source", ["let x: int32 || string = 1", "fn f(v: Circle) -> None:\n    print(v is int32 | None)"]
)
def test_other_places_take_no_chain(native_check_binary: Path, tmp_path: Path, source: str) -> None:
    assert diagnostics(native_check_binary, tmp_path, source + "\n")


EXPRESSIONS = """fn twice(value: int32) -> int32:
    return value * 2
fn kind[T](value: T) -> string:
    return 'generic'
fn main() -> None:
    let a: int32 = 1
    let b: int32 = 2
    print(a | b)
    print(a |> twice)
    print((a | b) is int32 ? 'no' : 'no')
    print(kind[int32 | string](a))  # a type keyword marks a type argument
    print(kind[list[int32] | string]([b]))
"""


def test_a_bar_in_a_value_stays_an_operator(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        EXPRESSIONS.replace("    print((a | b) is int32 ? 'no' : 'no')\n", ""), encoding="utf-8"
    )
    result = invoke(native_codegen, tmp_path, "build", "main.sl")
    assert result.returncode == 0, result.stdout + result.stderr
    run = subprocess.run([tmp_path / "build" / "main"], capture_output=True, text=True, check=False, timeout=30)
    assert (run.returncode, run.stdout) == (0, "3\n2\ngeneric\ngeneric\n")


INDEXES = """record Table:
    rows: list[int32]
    flag: int32 = 1
fn main() -> None:
    let a: int32 = 1
    let b: int32 = 2
    let items: list[int32] = [0, 10, 20, 30]
    let table = Table { rows: items }
    let grid: list[list[int32]] = [items]
"""


@pytest.mark.parametrize(
    "value",
    ["items[a | b]", "table.rows[table.flag | b]", "items[grid[a | a][b] | a]", "grid[table.flag | a][b | a](a)"],
)
def test_a_bar_in_brackets_stays_an_index(native_check_binary: Path, tmp_path: Path, value: str) -> None:
    def report(written: str) -> list[tuple[object, ...]]:
        found = diagnostics(native_check_binary, tmp_path, f"{INDEXES}    let _ = {written}\n")
        return [(issue["code"], issue["message"], issue["line"], issue["column"]) for issue in found]

    # `^` binds tighter than `|` and no type has it, so it shows how the index reads.
    expected = report(value.replace("|", "^"))
    assert expected
    assert report(value) == expected


EFFECTS = """effect Log:
    fn say(text: string) -> None:
        ...
fn choose() -> {kind} & {{Log}}:
    perform Log.say('chosen')
    return {value}
fn call() -> None & {{Log}}:
    let _ = choose()
"""


@pytest.mark.parametrize(
    ("kind", "bracket", "value"),
    [
        ("int32 | string", "Union[int32, string]", "1"),
        # No union holds a callable. Both spellings leave the effect to the function.
        ("int32 | Callable[None]", "Union[int32, Callable[None]]", "1"),
        ("Callable[None] | int32", "Union[Callable[None], int32]", "1"),
    ],
)
def test_a_clause_after_a_chain_belongs_to_the_function(
    native_check_binary: Path, tmp_path: Path, kind: str, bracket: str, value: str
) -> None:
    def report(written: str) -> list[tuple[object, ...]]:
        found = diagnostics(native_check_binary, tmp_path, EFFECTS.format(kind=written, value=value))
        return [(issue["code"], issue["message"], issue["line"]) for issue in found]

    expected = report(bracket)
    assert report(kind) == expected
    assert len(expected) == (0 if "Callable" not in bracket else 1), expected


LIBRARY = """from std.files.io import IoError

export record ConfigError:
    message: string

export fn load(name: string) -> Result[string, IoError | ConfigError]:
    if name == '':
        return Err(ConfigError { message: 'empty' })
    return Ok(name)

export fn keep(value: Union[int32, string]) -> int32 | string:
    return value
"""

PROGRAM = """from library import ConfigError, keep, load
from std.files.io import IoError

fn same[T](value: T) -> T:
    return value

fn report(result: Result[string, Union[ConfigError, IoError]]) -> None:
    match result:
        Ok(value) => print(value)
        Err(error) => print(match error:
            io: IoError => 'io'
            config: ConfigError => config.message
        )

fn main() -> None:
    report(load('a'))
    report(load(''))
    for value in [keep(int32(7)), keep('offline')]:
        print(match same[string | int32](value):
            n: int32 => `{n}`
            s: string => s
        )
"""


@pytest.mark.parametrize("optimize", [(), ("--optimize",)])
def test_spellings_meet_across_an_import(native_codegen: Path, tmp_path: Path, optimize: tuple[str, ...]) -> None:
    (tmp_path / "library.sl").write_text(LIBRARY, encoding="utf-8")
    (tmp_path / "main.sl").write_text(PROGRAM, encoding="utf-8")
    result = invoke(native_codegen, tmp_path, "build", "main.sl", *optimize)
    assert result.returncode == 0, result.stdout + result.stderr
    run = subprocess.run([tmp_path / "build" / "main"], capture_output=True, text=True, check=False, timeout=30)
    assert (run.returncode, run.stdout) == (0, "a\nempty\n7\noffline\n")


@pytest.mark.parametrize(
    ("source", "canonical"),
    [
        ("let x:int32|string=1\n", "let x: int32 | string = 1\n"),
        (
            "fn f(a:list[int32]  |  None, b: Union[int32,string]) ->int32|string:  # a | b\n  return a\n",
            "fn f(a: list[int32] | None, b: Union[int32, string]) -> int32 | string:  # a | b\n    return a\n",
        ),
        (
            "let x: map[string,\n            list[int32]|bool] = {}\n",
            "let x: map[string,\n    list[int32] | bool] = {}\n",
        ),
    ],
)
def test_the_formatter_keeps_the_spelling(native_codegen: Path, tmp_path: Path, source: str, canonical: str) -> None:
    for given in (source, canonical):
        result = invoke(native_codegen, tmp_path, "fmt", "--stdin", data=given)
        assert (result.returncode, result.stdout, result.stderr) == (0, canonical, ""), given
