"""`_` drops its value at once: nothing can name it, so a file or a socket must not stay open for it.

Coverage program: docs/examples/02-intermediate/22b-open-files.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# A file writes its text when the last reference goes away, so the text tells whether anything still holds the file.
FILES = """import std.files.fs as fs
from std.files.io import File, IoError

fn made(path: string) -> Result[File, IoError]:
    let file = try fs.create(path)
    try file.write('x')
    return Ok(file)

fn show(name: string, path: string) -> Result[None, IoError]:
    print(`{name}: {(try fs.read_text(path)) == 'x' ? 'closed' : 'open'}`)
    return Ok(None)

"""


def check(tmp_path: Path, source: str, expected: list[str]) -> None:
    source = f"{FILES}{source}".replace("PATH", f"'{tmp_path / 'file'}'")
    run_with_asan(tmp_path, source, "".join(f"{line}\n" for line in expected))


def test_let_drops_the_value_at_once(tmp_path: Path) -> None:
    source = """class Holder:
    pub file: File

    pub fn new(file: File) -> None:
        self.file = file

let _ = made(PATH)
let first = fs.read_text(PATH)

fn main() -> Result[None, IoError]:
    let p = PATH
    print(first)
    try made(p)
    try show('statement', p)
    let _ = try made(p)
    try show('try', p)
    let _ = made(p)
    try show('result', p)
    let files = [try made(p)]
    let _ = files.pop()
    try show('pop', p)
    let _ = [try made(p)]
    try show('list', p)
    let _ = {'a': try made(p)}
    try show('map', p)
    let _: Option[File] = try made(p)
    try show('option', p)
    let _: Union[File, int32] = try made(p)
    try show('union', p)
    let _ = Holder(try made(p))
    try show('class', p)
    let kept = try made(p)
    let _ = lambda => kept
    # A second name still holds this one.
    let _ = kept
    try show('kept', p)
    try kept.close()
    if len(files) == 0:
        let _ = try made(p)
        try show('block', p)
    for _ in 0..2:
        let _ = try made(p)
        try show('loop', p)
    let (_, one) = (try made(p), 1)
    try show('tuple', p)
    let ((_, two), three) = ((try made(p), 2), 3)
    try show('nested tuple', p)
    let (four, ..._) = (4, try made(p), 5)
    try show('rest', p)
    match made(p):
        Ok(_) => print('made')
        Err(_) => print('error')
    try show('match', p)
    return Ok(None)
"""
    closed = "try result pop list map option union class".split()
    after = ["block", "loop", "loop", "tuple", "nested tuple", "rest"]
    expected = ["Ok(x)", "statement: closed", *(f"{name}: closed" for name in closed), "kept: open"]
    check(tmp_path, source, [*expected, *(f"{name}: closed" for name in after), "made", "match: closed"])


def test_the_result_of_an_effect(tmp_path: Path) -> None:
    source = """effect Give:
    fn give() -> Result[File, IoError]:
        ...

fn take(p: string) -> Result[int32, IoError] & {Give}:
    let _ = perform Give.give()
    try show('perform', p)
    let _ = try made(p)
    try show('after', p)
    let named = perform Give.give()
    try show('named', p)
    let _ = named
    return Ok(1)

fn main() -> Result[None, IoError]:
    let p = PATH
    let taken = handle take(p):
        effect Give.give():
            return resume made(p)
    print(taken)
    return Ok(None)
"""
    check(tmp_path, source, ["perform: closed", "after: closed", "named: open", "Ok(1)"])


def test_a_discarded_task_goes_on(tmp_path: Path) -> None:
    source = """import std.files.io as io
import std.chrono.time as time
from std.files.io import IoError

async fn say(text: string) -> Result[string, IoError]:
    await time.sleep(time.milliseconds(1))
    print(text)
    return Ok(text)

async fn main() -> Result[None, IoError]:
    let _ = spawn(say('spawned'))
    let _ = say('never runs')
    let _ = await say('awaited')
    let _ = try await say('tried')
    let _ = await spawn(say('both'))
    print('end')
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "spawned\nawaited\ntried\nboth\nend\n")


def test_functions_methods_generators_and_handlers(tmp_path: Path) -> None:
    source = """class Base[T]:
    pub items: list[T]

    pub fn new(items: list[T]) -> None:
        self.items = items

    pub fn skip(self) -> None:
        let _ = self.items.pop()

class Child(Base[File]):
    pub fn new(items: list[File]) -> None:
        super(items)

    pub fn skip_two(self, p: string) -> Result[None, IoError]:
        self.skip()
        try show('super', p)
        try made(p)
        return Ok(None)

fn ignore[T](value: T) -> None:
    let _ = value

fn numbers(p: string) -> Iterator[int32]:
    let files = [p]
    let _ = [files]
    yield 1
    let _ = files
    yield 2

fn work(p: string) -> Result[int32, IoError]:
    try:
        const _ = try made(p)
        try show('const in try', p)
        let _ = try fs.open('/nonexistent/x')
        print('never')
    catch IoError as error:
        let _ = error
        try show('catch', p)
    finally:
        let _ = [1]
        print('finally')
    return Ok(3)

fn count(p: string) -> Result[int32, PipelineError]:
    let total = 0
    for n in numbers(p):
        total += n
    return Ok(total)

fn main() -> Result[None, IoError]:
    let p = PATH
    let c = Child([try made(p)])
    try c.skip_two(p)
    ignore(try made(p))
    try show('generic', p)
    print(work(p))
    print(count(p))
    let _ = 5
    let _ = None
    let _ = `{len(p)}` == 'b'
    let _ = `{len(p)}`
    let _: Option[int32] = None
    let _ = ![1, 2]
    let _ = {1, 2}
    let _ = any([1, 2])
    return Ok(None)
"""
    names = ["super", "generic", "const in try", "catch"]
    check(tmp_path, source, [*(f"{name}: closed" for name in names), "finally", "Ok(3)", "Ok(3)"])


def test_an_async_function_drops_the_value_before_it_goes_on(tmp_path: Path) -> None:
    source = """import std.concurrent.worker as worker
from std.concurrent.worker import Receiver, Sender, WorkerError

async fn receiver(senders: list[Sender[int64]]) -> Result[Receiver[int64], WorkerError]:
    let (out, numbers) = try worker.channel[int64](4)
    senders.append(out)
    return Ok(numbers)

async fn main() -> Result[None, WorkerError]:
    let senders: list[Sender[int64]] = []
    let _ = await receiver(senders)
    print(await worker.send(senders.get(0), int64(1)))
    let _ = try await receiver(senders)
    print(await worker.send(senders.get(1), int64(2)))
    let _ = (try await receiver(senders), 1)
    print(await worker.send(senders.get(2), int64(3)))
    let (_, n) = (try await receiver(senders), 1)
    print(await worker.send(senders.get(3), int64(4)))
    let _ = await spawn(receiver(senders))
    print(await worker.send(senders.get(4), int64(5)))
    let named = await receiver(senders)
    print(await worker.send(senders.get(5), int64(6)))
    return Ok(None)
"""
    closed = "Err(WorkerError { reason: Closed, message: send: the channel is closed })\n"
    run_with_asan(tmp_path, source, closed * 5 + "Ok(None)\n")
