"""SEP-123 asynchronous scopes and loans in the native compiler. Expected output is written from the SEP."""

from pathlib import Path
import subprocess

import pytest

from src.runtime_sources import RuntimeParts

from tests.frontend.test_native_injection import run, refusal, STORAGE
from tests.frontend.test_native_objects import build_and_run

pytestmark = pytest.mark.e2e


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


BASKET_LOAN = """let stash: list[list[int32]] = []

fn append(x: list[int32]) -> None:
    let _ = x.len()

fn pick(a: int32, b: list[int32]) -> None:
    let _ = a

class Stash:
    pub items: list[list[int32]] = []

    fn new():
        self.items := []

    pub fn append(self, value: list[int32]) -> None:
        self.items.append(value)

fn basket() -> Resource[list[int32]]:
    let items: list[int32] = [1]
    yield items
    print('close')

"""


@pytest.mark.parametrize(
    "consumer",
    [
        # A method of the same name as a harmless function of the module.
        "@inject(cart=basket)\nfn leak(cart: list[int32]) -> None:\n    stash.append(cart)\n",
        "@inject(cart=basket)\nfn leak(cart: list[int32], into: Stash = Stash()) -> None:\n    into.append(cart)\n",
        # The piped value is the first argument, so `cart` is the second.
        "fn keep(a: int32, b: list[int32]) -> None:\n    stash.append(b)\n\n"
        "@inject(cart=basket)\nfn leak(cart: list[int32]) -> None:\n    let n: int32 = 3\n    n |> keep(cart)\n",
    ],
    ids=["method", "method of a parameter", "pipe"],
)
def test_a_call_cannot_hide_where_a_loan_goes(native_codegen: Path, tmp_path: Path, consumer: str) -> None:
    source = f"{BASKET_LOAN}{consumer}\nfn main() -> None:\n    leak()\n"
    assert "may outlive its release" in refusal(native_codegen, tmp_path, source)


def test_a_piped_borrow_is_checked_at_its_own_parameter(native_codegen: Path, tmp_path: Path) -> None:
    consumer = "@inject(cart=basket)\nfn use(cart: list[int32]) -> None:\n    let n: int32 = 3\n    n |> pick(cart)\n"
    result = run(native_codegen, tmp_path, f"{BASKET_LOAN}{consumer}\nfn main() -> None:\n    use()\n")
    assert (result.returncode, result.stdout) == (0, "close\n"), result.stderr


@pytest.mark.parametrize(
    "setup",
    ["    yield cache\n", "    let items = cache\n    yield items\n"],
    ids=["value", "alias"],
)
def test_a_local_of_another_function_hides_no_module_value(native_codegen: Path, tmp_path: Path, setup: str) -> None:
    source = f"""let cache: list[int32] = [1]

fn other(cache: int32) -> int32:
    let items = cache
    return items

fn basket() -> Resource[list[int32]]:
{setup}    print('close')

@inject(cart=basket)
fn use(cart: list[int32]) -> None:
    print(cart.len())

fn main() -> None:
    use()
"""
    assert "cannot hand off a value that a module also holds" in refusal(native_codegen, tmp_path, source)


@pytest.mark.parametrize(
    "setup",
    [
        "    let held: int64 = 0\n    held := await take()\n    await slow()\n",
        "    let held: int64 = 1\n    await take()\n    await slow()\n",
        "    let held: int64 = 1\n    let _ = await take()\n    try check()\n",
    ],
    ids=["assignment", "statement", "discard"],
)
def test_every_acquiring_await_must_reach_the_handoff(native_codegen: Path, tmp_path: Path, setup: str) -> None:
    source = f"""record Failed:
    text: string

async fn take() -> int64:
    return 1

async fn give(n: int64) -> None:
    print(n)

async fn slow() -> None:
    return

fn check() -> Result[None, Failed]:
    return Ok(None)

async fn res() -> Resource[int64, Failed]:
{setup}    yield held
    await give(held)

@inject(res)
async fn use(res: int64) -> Result[None, Failed]:
    print(res)
    return Ok(None)

async fn main() -> None:
    let _ = await use()
"""
    assert "must reach 'yield'" in refusal(native_codegen, tmp_path, source)


def test_a_task_spawned_by_a_release_runs(native_codegen: Path, tmp_path: Path) -> None:
    source = """import std.chrono.time as time

async fn note() -> None:
    await time.sleep(time.milliseconds(1))
    print('spawned by release ran')

async fn res() -> Resource[int32]:
    yield 1
    let _ = spawn(note())
    print('release')

@inject(res)
async fn use(res: int32) -> None:
    print(res)

async fn main() -> None:
    await use()
    print('end')
"""
    result = run_async(native_codegen, tmp_path, source)
    assert (result.returncode, result.stdout) == (0, "1\nrelease\nend\nspawned by release ran\n"), result.stderr
