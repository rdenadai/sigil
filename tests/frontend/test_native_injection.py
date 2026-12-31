"""SEP-123 injection in the native compiler. Expected output is written from the SEP."""

from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run

pytestmark = pytest.mark.e2e


def run(native_codegen: Path, root: Path, source: str, *, files: bool = False) -> None:
    (root / "main.sl").write_text(source, encoding="utf-8")
    return build_and_run(native_codegen, root, files=files)


def refusal(native_codegen: Path, root: Path, source: str) -> str:
    (root / "main.sl").write_text(source, encoding="utf-8")
    # A program that the same test built before must not look like this one.
    (root / "program.o").unlink(missing_ok=True)
    built = subprocess.run(
        [native_codegen, "compile-object", root / "main.sl", root / "program.o"],
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert built.returncode != 0, "the program was accepted"
    assert not (root / "program.o").exists()
    return built.stdout + built.stderr


PROVIDERS = """fn base() -> int32:
    print('base')
    return 10

@inject(base)
fn doubled(base: int32) -> int32:
    return base * 2

@inject(base, twice=doubled)
fn score(base: int32, offset: int32, twice: int32) -> int32:
    return base + twice + offset

fn main() -> None:
    print(score(2))
    print(score(2, twice=5))
    print(score(2, base=7))
"""

BASKET = """fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

@inject(cart=basket)
fn count(cart: list[int32], item: int32) -> int32:
    cart.append(item)
    return int32(cart.len())

fn main() -> None:
    print(count(7))
    let mine: list[int32] = []
    print(count(8, cart=mine))
    print(mine.len())
"""

FILES = """import std.files.fs as fs
from std.files.io import File, IoError

fn source() -> Resource[File, IoError]:
    let file = try fs.open('INPUT')
    yield file
    print('closing')
    try file.close()

@inject(source)
fn read_input(source: File) -> Result[string, IoError]:
    let text = try source.read_text()
    return Ok(text)

fn main() -> None:
    match read_input():
        Ok(text) => print(text)
        Err(_) => print('io error')
"""


def test_shared_provider_and_overrides(native_codegen: Path, tmp_path: Path) -> None:
    result = run(native_codegen, tmp_path, PROVIDERS)
    assert (result.returncode, result.stdout, result.stderr) == (0, "base\n32\nbase\n17\nbase\n29\n", "")


def test_managed_value_and_caller_owned_override(native_codegen: Path, tmp_path: Path) -> None:
    result = run(native_codegen, tmp_path, BASKET)
    assert (result.returncode, result.stdout, result.stderr) == (0, "open\nclose\n1\n1\n1\n", "")


@pytest.mark.parametrize(("content", "expected"), [("abc", "closing\nabc\n"), (None, "io error\n")])
def test_fallible_resource(native_codegen: Path, tmp_path: Path, content: str | None, expected: str) -> None:
    source = tmp_path / "input.txt"
    if content is not None:
        source.write_text(content, encoding="utf-8")
    result = run(native_codegen, tmp_path, FILES.replace("INPUT", str(source)), files=True)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


ERRORS = """enum Failure:
    Setup
    Body
    Release

fn first(fail: bool) -> Result[None, Failure]:
    if fail:
        return Err(Failure.Release)
    return Ok(None)

fn outer() -> Resource[int32, Failure]:
    print('open outer')
    yield 1
    print('close outer')
    try first(OUTER)

fn inner(outer: int32) -> Resource[int32, Failure]:
    print('open inner')
    if SETUP:
        return Err(Failure.Setup)
    yield outer + 1
    print('close inner')
    try first(INNER)

@inject(outer)
fn provide(outer: int32) -> int32:
    return outer

@inject(outer, inner=nested)
fn work(outer: int32, inner: int32) -> Result[int32, Failure]:
    print('body')
    if BODY:
        return Err(Failure.Body)
    return Ok(outer + inner)

fn main() -> None:
    match work():
        Ok(value) => print(value)
        Err(failure) => print(match failure:
            Failure.Setup => 'setup'
            Failure.Body => 'body failed'
            Failure.Release => 'release failed')
"""


@pytest.mark.parametrize(
    ("setup", "body", "inner", "outer", "stdout", "secondary"),
    [
        ("false", "false", "false", "false", "body\nclose inner\nclose outer\n3\n", []),
        ("true", "false", "false", "false", "close outer\nsetup\n", []),
        ("false", "true", "false", "false", "body\nclose inner\nclose outer\nbody failed\n", []),
        ("false", "false", "true", "false", "body\nclose inner\nclose outer\nrelease failed\n", []),
        ("false", "true", "true", "true", "body\nclose inner\nclose outer\nbody failed\n", ["nested", "outer"]),
        ("false", "false", "true", "true", "body\nclose inner\nclose outer\nrelease failed\n", ["outer"]),
    ],
)
def test_failures_unwind_in_reverse_order(
    native_codegen: Path,
    tmp_path: Path,
    setup: str,
    body: str,
    inner: str,
    outer: str,
    stdout: str,
    secondary: list[str],
) -> None:
    source = ERRORS.replace("@inject(outer)\nfn provide(outer: int32) -> int32:\n    return outer\n\n", "")
    source = source.replace("fn inner(", "@inject(outer)\nfn nested(")
    for name, value in (("SETUP", setup), ("BODY", body), ("INNER", inner), ("OUTER", outer)):
        source = source.replace(name, value)
    result = run(native_codegen, tmp_path, source, files=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.replace("open outer\nopen inner\n", "") == stdout
    lines = result.stderr.splitlines()
    assert [line.split("'")[1] for line in lines] == secondary
    assert all(line.startswith("secondary error: release of ") for line in lines)


def test_graph_runs_each_node_once_and_releases_in_reverse(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn config() -> Resource[int32]:
    print('open config')
    yield 1
    print('close config')

@inject(config)
fn database(config: int32) -> Resource[int32]:
    print('open database')
    yield config + 1
    print('close database')

@inject(config, database)
fn service(config: int32, database: int32) -> None:
    print(config + database)

fn main() -> None:
    service()
    let callback: Callable[None] = service
    callback()
"""
    once = "open config\nopen database\n3\nclose database\nclose config\n"
    result = run(native_codegen, tmp_path, source)
    assert (result.returncode, result.stdout, result.stderr) == (0, once + once, "")


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (FILES.replace("-> Result[string, IoError]", "-> string").replace("return Ok(text)", "return text"), "can fail"),
        (BASKET.replace("return int32(cart.len())", "let kept = cart\n    return int32(kept.len())"), "outlive"),
        (BASKET.replace("return int32(cart.len())", "keep(cart)\n    return 1").replace(
            "@inject", "fn keep(value: list[int32]) -> None:\n    let holder: list[list[int32]] = []\n"
            "    holder.append(value)\n\n@inject"), "outlive"),
        (BASKET.replace("print(count(7))", "let direct = basket()"), "only @inject can acquire"),
        (BASKET.replace("yield items", "yield items\n    yield items"), "exactly one"),
        (BASKET.replace("cart: list[int32], item", "cart: list[string], item"), "not the type"),
        (BASKET.replace("cart=basket", "cart=basket, other=basket"), "has no parameter"),
        (PROVIDERS.replace("fn base() -> int32:", "@inject(base=doubled)\nfn base(base: int32) -> int32:"),
         "Injection cycle: "),
        (PROVIDERS.replace("fn doubled(base: int32)", "fn doubled(base: int32, extra: int32 = 1)"), "no injection"),
        (PROVIDERS.replace("offset: int32,", "offset: int32 = base,"), "cannot read the injected"),
    ],
)
def test_unsupported_and_invalid_programs_are_refused(
    native_codegen: Path, tmp_path: Path, source: str, message: str
) -> None:
    assert message in refusal(native_codegen, tmp_path, source)


def test_consumers_share_a_provider_and_keep_their_own_error_types(native_codegen: Path, tmp_path: Path) -> None:
    source = """enum Low:
    Broken

fn check(value: int32) -> Result[None, Low]:
    if value > 1:
        return Err(Low.Broken)
    return Ok(None)

fn one() -> Resource[int32, Low]:
    print('open')
    try check(1)
    yield 1
    print('close')

fn quiet() -> Resource[int32]:
    yield 2

@inject(a=one, b=quiet)
fn first(a: int32, b: int32) -> Result[None, Low]:
    print(a + b)
    return Ok(None)

@inject(a=one)
fn second(a: int32, extra: int32 = 4) -> Result[int32, Low]:
    return Ok(a + extra)

@inject(b=quiet)
fn silent(b: int32) -> None:
    print(b)

fn main() -> None:
    let done = first()
    match second(extra=8):
        Ok(value) => print(value)
        Err(_) => print('broken')
    match second(a=9):
        Ok(value) => print(value)
        Err(_) => print('broken')
    silent()
"""
    result = run(native_codegen, tmp_path, source, files=True)
    expected = "open\n3\nclose\nopen\nclose\n9\n13\n2\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


def test_an_unused_provider_is_checked(native_codegen: Path, tmp_path: Path) -> None:
    source = "fn bad() -> Resource[int32]:\n    yield 'text'\n\nfn main() -> None:\n    print(1)\n"
    assert "int32" in refusal(native_codegen, tmp_path, source)


def test_a_function_named_inject_keeps_its_meaning(native_codegen: Path, tmp_path: Path) -> None:
    source = """fn inject(operation: Callable[int32]) -> Callable[int32]:
    print('decorating')
    return operation

@inject
fn seven() -> int32:
    return 7

fn main() -> None:
    print(seven())
"""
    result = run(native_codegen, tmp_path, source)
    assert (result.returncode, result.stdout) == (0, "decorating\n7\n")


DIAMOND = """fn config() -> Resource[list[int32]]:
    let items: list[int32] = [1]
    print('open config')
    yield items
    print('close config')

@inject(config)
fn left(config: list[int32]) -> Resource[list[int32]]:
    config.append(2)
    print('open left')
    yield config
    print('close left')

@inject(config)
fn right(config: list[int32]) -> int32:
    config.append(3)
    return int32(config.len())

fn length(values: list[int32]) -> int64:
    return values.len()

@inject(left, right, config)
fn service(left: list[int32], right: int32, config: list[int32], extra: int32 = 0) -> None:
    print(length(left))
    print(right)
    for value in config:
        print(value + extra)

fn main() -> None:
    service()
    service(right=40, extra=100)
"""


@pytest.mark.parametrize("optimize", [[], ["--optimize"]])
def test_views_diamonds_and_override_copies(native_codegen: Path, tmp_path: Path, optimize: list[str]) -> None:
    result = run(native_codegen, tmp_path, DIAMOND)
    first = "open config\nopen left\n3\n3\n1\n2\n3\nclose left\nclose config\n"
    second = "open config\nopen left\n2\n40\n101\n102\nclose left\nclose config\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, first + second, "")
    shipped = subprocess.run(
        [native_codegen, "run", *optimize, tmp_path / "main.sl"], text=True, capture_output=True, timeout=60
    )
    assert (shipped.returncode, shipped.stdout) == (0, first + second), shipped.stderr


@pytest.mark.parametrize(
    "body",
    [
        "return cart",
        "fn later() -> int64:\n        return cart.len()\n    let kept = later\n    return []",
        "let holder: list[list[int32]] = []\n    holder.append(cart)\n    return []",
        "return cart.slice(0, 1)",
        "keep(cart)\n    return []",
    ],
)
def test_a_borrowed_value_cannot_leave_the_call(native_codegen: Path, tmp_path: Path, body: str) -> None:
    source = f"""fn keep(values: list[int32]) -> list[int32]:
    return values

fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    yield items

@inject(cart=basket)
fn leak(cart: list[int32]) -> list[int32]:
    {body}

fn main() -> None:
    let _ = leak()
"""
    assert "outlive" in refusal(native_codegen, tmp_path, source)


LOCAL_FAILURE = """fn parse(flag: bool) -> Result[int32, string]:
    if flag:
        return Err('bad')
    return Ok(4)

fn number() -> Resource[int32]:
    fn attempt() -> Result[int32, string]:
        let parsed = try parse(true)
        return Ok(parsed)
    let value = match attempt():
        Ok(found) => found
        Err(_) => 9
    yield value

@inject(number)
fn show(number: int32) -> None:
    print(number)

fn main() -> None:
    show()
"""

EFFECTS = """effect Log:
    fn write(message: string) -> None:
        ...

fn number() -> Resource[int32]:
    handle emit():
        effect Log.write(message):
            print(message)
            return resume None
    yield 3

fn emit() -> None & {Log}:
    perform Log.write('setup')

@inject(number)
fn show(number: int32) -> None:
    print(number)

fn main() -> None:
    show()
"""


def test_a_resource_provider_handles_its_own_failure(native_codegen: Path, tmp_path: Path) -> None:
    result = run(native_codegen, tmp_path, LOCAL_FAILURE)
    assert (result.returncode, result.stdout) == (0, "9\n"), result.stderr
    escaping = LOCAL_FAILURE.replace("    let value = match", "    let lost = try parse(false)\n    let value = match")
    refused = refusal(native_codegen, tmp_path, escaping)
    assert "return Result" in refused
    assert ":10000" not in refused


def test_only_an_effect_that_crosses_a_resource_scope_is_refused(native_codegen: Path, tmp_path: Path) -> None:
    result = run(native_codegen, tmp_path, EFFECTS)
    assert (result.returncode, result.stdout) == (0, "setup\n3\n"), result.stderr
    crossing = EFFECTS.replace("fn show(number: int32) -> None:\n", "fn show(number: int32) -> None & {Log}:\n")
    assert "cannot cross a resource scope" in refusal(native_codegen, tmp_path, crossing)


DATABASE = """class Database:
    queries: int32 = 0
    log: list[string] = []

    fn query(self, text: string) -> int32:
        self.log.append(text)
        self.queries := self.queries + 1
        return self.queries

    fn close(self) -> None:
        print(`closed after {self.queries}`)

fn database() -> Resource[Database]:
    let db = Database()
    yield db
    db.close()

fn ask(db: Database) -> int32:
    return db.query('b')

@inject(db=database)
fn work(db: Database) -> int32:
    let first = db.query('a')
    let second = ask(db)
    print(db.queries)
    return first * 10 + second

fn main() -> None:
    print(work())
"""


def test_a_class_resource_is_used_through_its_methods(native_codegen: Path, tmp_path: Path) -> None:
    result = run(native_codegen, tmp_path, DATABASE)
    assert (result.returncode, result.stdout, result.stderr) == (0, "2\nclosed after 2\n12\n", "")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("return self.queries\n\n", "registry.append(self)\n        return self.queries\n\n"),
        ("print(db.queries)", "let kept = db.log"),
        ("print(db.queries)", "print(db)"),
        ("class Database:\n", "class Database(Base):\n"),
    ],
)
def test_a_method_cannot_keep_a_borrowed_object(native_codegen: Path, tmp_path: Path, old: str, new: str) -> None:
    source = "class Base:\n    pub fn ping(self) -> None:\n        pass\n\n" + DATABASE.replace(old, new)
    assert "outlive" in refusal(native_codegen, tmp_path, source)


def test_an_exported_consumer_keeps_its_private_providers(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "lib.sl").write_text(
        """fn number() -> Resource[int32]:
    print('open')
    yield 5
    print('close')

@inject(number)
export fn read(number: int32) -> int32:
    return number + 1
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        "from lib import read\n\nfn main() -> None:\n    print(read())\n", encoding="utf-8"
    )
    shipped = subprocess.run(
        [native_codegen, "run", tmp_path / "main.sl"], text=True, capture_output=True, timeout=60
    )
    assert (shipped.returncode, shipped.stdout) == (0, "open\nclose\n6\n"), shipped.stderr


STORAGE = """export class Db:
    pub name: string = 'main'
    pub rows: list[int32] = []

class Config:
    pub name: string = 'private'

fn config() -> Config:
    print('config')
    return Config()

fn helper() -> string:
    return 'storage helper'

@inject(settings=config)
export fn db(settings: Config) -> Resource[Db]:
    print(`open {settings.name} by {helper()}`)
    yield Db()
    print('close')

export fn prefix() -> string:
    print('prefix')
    return 'row'

export fn boom() -> Resource[int32]:
    let values: list[int32] = []
    yield 1
    print(values.get(3))

@inject(db, label=prefix)
export fn save(value: int32, db: Db, label: string) -> int32:
    db.rows.append(value)
    print(`{label} {db.name} {value}`)
    return int32(db.rows.len())
"""

IMPORTING = """import storage
from storage import db as database, save, Db

fn helper() -> string:
    return 'main helper'

@inject(one=database, two=storage.db)
fn both(one: Db, two: Db) -> None:
    print(1)

fn main() -> None:
    both()
    print(save(5))
    let mine = Db()
    print(save(6, db=mine))
    print(mine.rows.len())
    print(helper())
"""

IMPORTED_FAILURES = """export class DbError:
    pub text: string = 'down'

class Pool:
    pub size: int32 = 2

fn pool() -> Resource[Pool, DbError]:
    print('pool open')
    yield Pool()
    print('pool close')

@inject(pool)
export fn connection(pool: Pool) -> Resource[int32, DbError]:
    print('connect')
    yield pool.size
    print('disconnect')

@inject(connection)
export fn query(label: string, connection: int32) -> Result[int32, DbError]:
    print(label)
    return Ok(connection)
"""

IMPORTED_RESULTS = """from files import query, DbError, connection

@inject(c=connection)
fn run(c: int32) -> Result[int32, DbError]:
    return query('inner', connection=c)

fn show(result: Result[int32, DbError]) -> None:
    print(match result:
        Ok(value) => f(value)
        Err(e) => e.text)

fn f(value: int32) -> string:
    return `{value}`

fn main() -> None:
    show(run())
    show(query('direct'))
"""


TRAPPING = """from storage import boom

@inject(n=boom)
fn use_it(n: int32) -> None:
    print(n)

fn main() -> None:
    use_it()
"""


def test_imported_providers_resolve_names_where_they_are_declared(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "storage.sl").write_text(STORAGE, encoding="utf-8")
    result = run(native_codegen, tmp_path, IMPORTING)
    opened = "config\nopen private by storage helper\n"
    expected = f"{opened}1\nclose\n{opened}prefix\nrow main 5\nclose\n1\nprefix\nrow main 6\n1\n1\nmain helper\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


def test_a_trap_in_an_imported_provider_names_its_own_line(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "storage.sl").write_text(STORAGE, encoding="utf-8")
    built = run(native_codegen, tmp_path, TRAPPING)
    assert built.returncode != 0
    assert "list.get: index 3 out of range for length 0" in built.stderr
    assert "storage.sl:28:11" in built.stderr


def test_imported_fallible_providers_and_private_dependencies(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "files.sl").write_text(IMPORTED_FAILURES, encoding="utf-8")
    result = run(native_codegen, tmp_path, IMPORTED_RESULTS, files=True)
    opened = "pool open\nconnect\n"
    closed = "disconnect\npool close\n2\n"
    expected = f"{opened}inner\n{closed}{opened}direct\n{closed}"
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


def test_a_method_named_like_an_injected_function_is_not_overridden(native_codegen: Path, tmp_path: Path) -> None:
    source = """class Board:
    fn new():
        let _ = 0

    pub fn score(self, base: int32) -> int32:
        return base

fn base() -> int32:
    return 1

@inject(base)
fn score(base: int32) -> int32:
    return base

fn main() -> None:
    let b = Board()
    print(b.score(base=7))
    print(score(base=5))
    print(score())
"""
    result = run(native_codegen, tmp_path, source)
    assert (result.returncode, result.stdout) == (0, "7\n5\n1\n"), result.stderr
