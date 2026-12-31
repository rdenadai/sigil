"""SEP-123 injection in the native compiler. Expected output is written from the SEP."""

from pathlib import Path
import subprocess

import pytest

from src.runtime_sources import RuntimeParts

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


def run_async(native_codegen: Path, root: Path, source: str) -> subprocess.CompletedProcess[str]:
    (root / "main.sl").write_text(source, encoding="utf-8")
    runtime = RuntimeParts(async_runtime=True, event_loop=True)
    return build_and_run(native_codegen, root, runtime=runtime)


ASYNC_SCOPE = """async fn acquire() -> int32:
    return 21

async fn release(value: int32) -> None:
    print(value)

async fn ticket() -> Resource[int32]:
    let value = await acquire()
    yield value
    await release(value)

@inject(ticket)
async fn twice(ticket: int32) -> int32:
    return ticket * 2

async fn main() -> None:
    print(await twice())
"""

CANCELLED_SCOPES = """from std.chrono.time import sleep, Duration

async fn pause(ms: int64) -> None:
    let _ = await sleep(Duration(ms * 1000000))

async fn outer() -> Resource[int32]:
    print('open outer')
    yield 1
    await pause(20)
    print('close outer')

@inject(outer)
async fn inner(outer: int32) -> Resource[int32]:
    print('open inner')
    yield outer + 1
    await pause(20)
    print('close inner')

async fn slow() -> Resource[int32]:
    print('open slow')
    await pause(50)
    print('slow ready')
    yield 3
    print('close slow')

@inject(inner)
async fn worker(inner: int32) -> None:
    print('body start')
    await pause(100)
    print('body end')

@inject(outer, slow)
async fn pending(outer: int32, slow: int32) -> None:
    print('never')

@inject(inner)
async fn quick(inner: int32) -> None:
    print('quick')

async fn after(ms: int64, task: Task[None]) -> None:
    await pause(ms)
    print('cancelling')
    cancel(task)
    cancel(task)

async fn run(task: Task[None], ms: int64) -> None:
    let running = spawn(task)
    await after(ms, running)
    await pause(200)
    print('done')

async fn main() -> None:
    await run(worker(), 30)
    print('--')
    await run(pending(), 10)
    print('--')
    await run(quick(), 10)
"""

ASYNC_FAILURES = """from std.chrono.time import sleep, Duration
from std.concurrent.tasks import group

record Failed:
    text: string

async fn pause(ms: int64) -> None:
    let _ = await sleep(Duration(ms * 1000000))

fn check(fail: bool) -> Result[None, Failed]:
    if fail:
        return Err(Failed { text: 'release failed' })
    return Ok(None)

async fn base() -> Resource[int32, Failed]:
    print('open base')
    yield 1
    await pause(5)
    print('close base')

@inject(base)
async fn broken(base: int32) -> Resource[int32, Failed]:
    print('open broken')
    yield base + 1
    await pause(30)
    print('close broken')
    try check(true)

@inject(broken)
async fn ok(broken: int32) -> Result[int32, Failed]:
    return Ok(broken)

@inject(broken)
async fn slow(broken: int32) -> Result[int32, Failed]:
    await pause(100)
    return Ok(broken)

@inject(broken)
async fn bad(broken: int32) -> Result[int32, Failed]:
    return Err(Failed { text: 'body failed' })

fn show(result: Result[int32, Failed]) -> None:
    match result:
        Ok(value) => print(value)
        Err(e) => print(e.text)

async fn failing() -> Result[None, Failed]:
    await pause(10)
    return Err(Failed { text: 'sibling' })

async fn both() -> Result[None, Failed]:
    let sibling = spawn(failing())
    let work = spawn(slow())
    let _ = try await sibling
    let _second = try await work
    return Ok(None)

async fn stop(task: Task[Result[int32, Failed]], ms: int64) -> None:
    let running = spawn(task)
    await pause(ms)
    cancel(running)
    await pause(100)
    print('done')

async fn main() -> None:
    show(await ok())
    print('--')
    show(await bad())
    print('-- cancel in body')
    await stop(slow(), 10)
    print('-- cancel in release')
    await stop(ok(), 15)
    print('-- cancel after a failed body')
    await stop(bad(), 15)
    print('-- group')
    match await group(both()):
        Ok(_) => print('unexpected')
        Err(e) => print(e.text)
    print('-- detached')
    let left = spawn(ok())
    print('end of main')
"""


def test_async_resource(native_codegen: Path, tmp_path: Path) -> None:
    result = run_async(native_codegen, tmp_path, ASYNC_SCOPE)
    assert (result.returncode, result.stdout, result.stderr) == (0, "21\n42\n", "")


def test_a_cancelled_scope_releases_in_reverse_order(native_codegen: Path, tmp_path: Path) -> None:
    result = run_async(native_codegen, tmp_path, CANCELLED_SCOPES)
    body = "open outer\nopen inner\nbody start\ncancelling\nclose inner\nclose outer\ndone\n"
    setup = "open outer\nopen slow\ncancelling\nclose outer\ndone\n"
    release = "open outer\nopen inner\nquick\ncancelling\nclose inner\nclose outer\ndone\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, f"{body}--\n{setup}--\n{release}", "")


def test_async_release_failures(native_codegen: Path, tmp_path: Path) -> None:
    result = run_async(native_codegen, tmp_path, ASYNC_FAILURES)
    scope = "open base\nopen broken\nclose broken\n"
    closed = "close base\n"
    expected = (
        f"{scope}{closed}release failed\n--\n{scope}{closed}body failed\n"
        f"-- cancel in body\n{scope}{closed}done\n-- cancel in release\n{scope}{closed}done\n"
        f"-- cancel after a failed body\n{scope}{closed}done\n"
        f"-- group\n{scope}{closed}sibling\n-- detached\nend of main\n{scope}{closed}"
    )
    assert (result.returncode, result.stdout) == (0, expected)
    secondary = "secondary error: release of 'broken' at line 22 failed with Failed\n"
    lost = "secondary error: the body of 'bad' at line 39 failed with Failed, and the call was cancelled\n"
    assert result.stderr == secondary * 3 + secondary + lost + secondary


def test_a_synchronous_scope_refuses_an_async_provider(native_codegen: Path, tmp_path: Path) -> None:
    output = refusal(
        native_codegen,
        tmp_path,
        """async fn value() -> int32:
    return 1

@inject(value)
fn use_it(value: int32) -> None:
    print(value)

fn main() -> None:
    use_it()
""",
    )
    assert "cannot inject the async provider 'value'" in output


def test_an_async_scope_refuses_a_blocking_provider(native_codegen: Path, tmp_path: Path) -> None:
    output = refusal(
        native_codegen,
        tmp_path,
        """import std.files.fs as fs

fn settings() -> Resource[bool]:
    yield fs.exists('settings')

@inject(settings)
async fn use_it(settings: bool) -> None:
    print(settings)

async fn main() -> None:
    await use_it()
""",
    )
    assert "Blocking call in async fn" in output


BORROWING = """from storage import db as database, Db

class Holder:
    pub rows: list[int32] = []

    pub fn size(self) -> int32:
        return int32(self.rows.len())

record Info:
    name: string

fn peek(db: Db) -> string:
    return db.name

fn info() -> Resource[Info]:
    let item = Info { name: 'record' }
    yield item

@inject(one=database, info=info)
fn use_all(one: Db, info: Info) -> None:
    one.rows.append(3)
    print(one.rows.len())
    print(peek(one))
    fn count() -> int64:
        return one.rows.len()
    print(count())
    print(info.name)

fn main() -> None:
    use_all()
"""

GLOBAL_HANDOFF = """let shared: list[int32] = []

fn held() -> Resource[list[int32]]:
    yield shared

@inject(held)
fn use_it(held: list[int32]) -> None:
    held.append(1)

fn main() -> None:
    use_it()
"""

STATIC_HANDOFF = """class Registry:
    pub static items: list[int32] = []

fn held() -> Resource[list[int32]]:
    yield Registry.items

@inject(held)
fn use_it(held: list[int32]) -> None:
    held.append(1)

fn main() -> None:
    use_it()
"""

STORED_HANDOFF = """let registry: list[list[int32]] = []

fn keep(items: list[int32]) -> None:
    registry.append(items)

fn held() -> Resource[list[int32]]:
    let items: list[int32] = []
    keep(items)
    yield items

@inject(held)
fn use_it(held: list[int32]) -> None:
    held.append(1)

fn main() -> None:
    use_it()
"""

RETURNING_CLOSURE = """fn held() -> Resource[list[int32]]:
    let items: list[int32] = []
    yield items

@inject(held)
fn use_it(held: list[int32]) -> None:
    fn get() -> list[int32]:
        return held
    print(get().len())

fn main() -> None:
    use_it()
"""


def test_loans_cross_modules_records_and_local_functions(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "storage.sl").write_text(STORAGE, encoding="utf-8")
    result = run(native_codegen, tmp_path, BORROWING)
    assert (result.returncode, result.stdout, result.stderr) == (
        0, "config\nopen private by storage helper\n1\nmain\n1\nrecord\nclose\n", "")


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (GLOBAL_HANDOFF, "a value that a module also holds"),
        (STORED_HANDOFF, "a value that a module also holds"),
        (STATIC_HANDOFF, "a value that a module also holds"),
        (RETURNING_CLOSURE, "Borrowed resource 'held' may outlive"),
    ],
)
def test_values_that_would_outlive_their_release(
    native_codegen: Path, tmp_path: Path, source: str, message: str
) -> None:
    assert message in refusal(native_codegen, tmp_path, source)


def test_diagnostics_have_codes_and_name_the_release_boundary(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(RETURNING_CLOSURE, encoding="utf-8")
    checked = subprocess.run(
        [native_codegen, "check", tmp_path / "main.sl"], text=True, capture_output=True, timeout=30
    )
    output = checked.stdout + checked.stderr
    assert checked.returncode != 0
    assert "error[E0441]" in output
    assert "Injected from 'held' at line 5 and released when 'use_it' ends" in output


@pytest.mark.parametrize(
    ("example", "expected"),
    [
        (
            "02-intermediate/42-injection.sl",
            "name\nopen sales\nclose sales\n1\n1\nflush\nthe ledger could not be closed\n",
        ),
        ("04-expert/21q-async-injection.sl", "take\ngive back\n42\ntake\ngive back\ndone\n"),
    ],
)
def test_the_examples(native_codegen: Path, tmp_path: Path, example: str, expected: str) -> None:
    source = (Path(__file__).resolve().parents[2] / "docs/examples" / example).read_text(encoding="utf-8")
    result = run_async(native_codegen, tmp_path, source)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


ASYNC_LOAN = """class Connection:
    pub id: int32 = 7

    pub async fn ping(self) -> int32:
        return self.id

async fn connection() -> Resource[Connection]:
    yield Connection()
    print('closed')

async fn read(connection: Connection) -> int32:
    return connection.id

@inject(connection)
async fn use_it(connection: Connection) -> int32:
    BODY

async fn main() -> None:
    print(await use_it())
"""


def test_an_async_function_borrows_in_a_direct_await(native_codegen: Path, tmp_path: Path) -> None:
    body = "let first = await read(connection)\n    return first + await connection.ping()"
    result = run_async(native_codegen, tmp_path, ASYNC_LOAN.replace("BODY", body))
    assert (result.returncode, result.stdout, result.stderr) == (0, "closed\n14\n", "")


@pytest.mark.parametrize(
    "body",
    [
        "let task = read(connection)\n    return await task",
        "let task = spawn(read(connection))\n    return await task",
        "let task = spawn(connection.ping())\n    return await task",
        "let task = connection.ping()\n    return await task",
    ],
)
def test_a_task_cannot_keep_a_loan(native_codegen: Path, tmp_path: Path, body: str) -> None:
    assert "outlive" in refusal(native_codegen, tmp_path, ASYNC_LOAN.replace("BODY", body))


def test_a_borrowing_task_has_no_finally(native_codegen: Path, tmp_path: Path) -> None:
    source = ASYNC_LOAN.replace("BODY", "return await read(connection)").replace(
        "    return connection.id\n",
        "    try:\n        return 1\n    finally:\n        print(connection.id)\n",
    )
    assert "outlive" in refusal(native_codegen, tmp_path, source)


# The acquisition cancels its own scope, so that the cancel and its value meet.
RACED_ACQUISITION = """from std.chrono.time import sleep, Duration

record Failed:
    text: string

let running: list[Task[None]] = []
let checked: list[Task[Result[int32, Failed]]] = []

fn stop_running() -> None:
    cancel(running.get(0))

fn stop_checked() -> None:
    cancel(checked.get(0))

async fn pause(ms: int64) -> None:
    let _ = await sleep(Duration(ms * 1000000))

async fn connect(fire: Callable[None], later: bool) -> list[int32]:
    await pause(5)
    print('cancel in connect')
    fire()
    if later:
        await pause(5)
    print('connected')
    return [41]

async fn disconnect(items: list[int32]) -> None:
    await pause(1)
    print(items.get(0))

async fn raced() -> Resource[list[int32]]:
    let items = await connect(stop_running, false)
    print('registered')
    yield items
    await disconnect(items)

async fn refused() -> Resource[list[int32]]:
    let items = await connect(stop_running, true)
    print('registered')
    yield items
    await disconnect(items)

async fn broken(fire: Callable[None]) -> Result[list[int32], Failed]:
    await pause(5)
    fire()
    return Err(Failed { text: 'no server' })

async fn failing() -> Resource[list[int32], Failed]:
    let items = try await broken(stop_checked)
    yield items
    await disconnect(items)

async fn plain() -> Resource[int32]:
    yield 1
    await pause(5)
    print('close plain')

@inject(items=raced)
async fn use_raced(items: list[int32]) -> None:
    print('body')

@inject(items=refused)
async fn use_refused(items: list[int32]) -> None:
    print('body')

@inject(items=failing)
async fn use_failing(items: list[int32]) -> Result[int32, Failed]:
    return Ok(1)

@inject(plain)
async fn use_plain(plain: int32) -> Result[int32, Failed]:
    print('body')
    return Err(Failed { text: 'body failed' })

async fn start(task: Task[None]) -> None:
    running.clear()
    running.append(spawn(task))
    await pause(100)
    print('done')

async fn stop(task: Task[Result[int32, Failed]], ms: int64) -> None:
    checked.clear()
    checked.append(spawn(task))
    if ms > 0:
        await pause(ms)
        cancel(checked.get(0))
    await pause(100)
    print('done')

async fn main() -> None:
    await start(use_raced())
    print('-- cancelled before it connects')
    await start(use_refused())
    print('-- setup error')
    await stop(use_failing(), 0)
    print('-- body error without a failing provider')
    await stop(use_plain(), 2)
"""


def test_a_cancel_that_races_an_acquisition_releases_its_value(native_codegen: Path, tmp_path: Path) -> None:
    result = run_async(native_codegen, tmp_path, RACED_ACQUISITION)
    expected = (
        "cancel in connect\nconnected\nregistered\n41\ndone\n"
        "-- cancelled before it connects\ncancel in connect\ndone\n"
        "-- setup error\ndone\n"
        "-- body error without a failing provider\nbody\nclose plain\ndone\n"
    )
    assert (result.returncode, result.stdout) == (0, expected)
    assert result.stderr == (
        "secondary error: setup or release of 'failing' at line 48 failed with Failed, and the call was cancelled\n"
        "secondary error: the body of 'use_plain' at line 71 failed with Failed, and the call was cancelled\n"
    )


@pytest.mark.parametrize("step", ["await acquire()", "let checked = try check()"])
def test_an_acquired_obligation_reaches_the_handoff_at_once(native_codegen: Path, tmp_path: Path, step: str) -> None:
    source = f"""async fn acquire() -> int32:
    return 1

async fn release(value: int32) -> None:
    print(value)

fn check() -> Result[int32, string]:
    return Ok(1)

async fn ticket() -> Resource[int32, string]:
    let value = await acquire()
    {step}
    yield value
    await release(value)

@inject(ticket)
async fn use_it(ticket: int32) -> Result[None, string]:
    return Ok(None)

async fn main() -> None:
    let _ = await use_it()
"""
    assert "'value' must reach 'yield' before another await or early exit" in refusal(native_codegen, tmp_path, source)


OVERRIDDEN_STORAGE = """let PREFIX: string = 'id'

fn number() -> int32:
    return 7

@inject(number)
export fn show(number: int32, name: string, label: string = PREFIX, width: int64 = 2) -> None:
    print(`{label} {name} {number} {width}`)
"""


@pytest.mark.parametrize(
    ("imports", "call"),
    [("from storage import show", "show"), ("import storage", "storage.show")],
)
def test_overriding_an_imported_function_keeps_its_defaults(
    native_codegen: Path, tmp_path: Path, imports: str, call: str
) -> None:
    (tmp_path / "storage.sl").write_text(OVERRIDDEN_STORAGE, encoding="utf-8")
    source = f"""{imports}

let PREFIX: string = 'other'

fn main() -> None:
    {call}('a')
    {call}('b', number=8)
    {call}('c', width=5, number=9)
    {call}(name='d', label='key', number=10)
    {call}('e', 'pos', number=11)
    print(PREFIX)
"""
    result = run(native_codegen, tmp_path, source)
    expected = "id a 7 2\nid b 8 2\nid c 9 5\nkey d 10 2\npos e 11 2\nother\n"
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")


HELD_ELSEWHERE = """let shared: list[int32] = [1]

class Repo:
    pub fn items(self) -> list[int32]:
        return shared

class Derived(Repo):
    pub extra: int32 = 0

fn current() -> list[int32]:
    return shared

fn source() -> Resource[list[int32]]:
SETUP
    yield held

@inject(held=source)
fn use_it(held: list[int32]) -> None:
    print(held.len())

fn main() -> None:
    use_it()
"""


@pytest.mark.parametrize(
    "setup",
    [
        "    let held = Repo().items()",
        "    let held = Derived().items()",
        "    let get: Callable[list[int32]] = current\n    let held = get()",
    ],
)
def test_a_module_value_cannot_come_through_a_method_or_function_value(
    native_codegen: Path, tmp_path: Path, setup: str
) -> None:
    output = refusal(native_codegen, tmp_path, HELD_ELSEWHERE.replace("SETUP", setup))
    assert "cannot hand off a value that a module also holds" in output
