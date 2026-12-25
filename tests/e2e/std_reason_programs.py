"""Programs that take errors of std, with and without the number of the system, through each part of the language."""

# Reading the memory of the process at address 0 is a failure without a name in IoReason: EIO, which is 5 on Linux.
_BROKEN = """fn broken() -> Result[string, IoError]:
    return fs.read_text('/proc/self/mem')
"""

# A value that C made equals, hashes, prints and copies like one that Sigil made.
VALUES = f"""import std.files.fs as fs
from std.files.io import IoError, IoReason
{_BROKEN}
record Kept:
    reason: IoReason
    count: int32
class Log:
    pub last: Option[IoReason] = None
    pub seen: list[IoReason] = []
fn say(reason: IoReason, mine: IoReason) -> None:
    print(`{{reason}} {{reason == mine}} {{mine == reason}} {{hash(reason) == hash(mine)}}`)
    print(clone(reason) == mine)
    let seen = {{reason, mine, IoReason.NotFound}}
    print(`{{seen.len()}} {{reason in seen}} {{mine in seen}}`)
    let names = {{mine: 'mine'}}
    print(names.get(reason, 'other'))
    let kept = Kept {{ reason: reason, count: 1 }}
    print(kept == Kept {{ reason: mine, count: 1 }})
    print(kept)
fn main() -> None:
    match broken():
        Err(error) => say(error.reason, IoReason.Other {{ errno: 5 }})
        _ => print('read')
    match fs.read_text('/no/file'):
        Err(error) => say(error.reason, IoReason.NotFound)
        _ => print('read')
    let log = Log()
    for path in ['/no/file', '/', '']:
        match fs.read_text(path):
            Err(error) => log.seen.append(error.reason)
            _ => print('read')
    match broken():
        Err(IoError {{ reason: IoReason.Other {{ errno }} }}) => print(errno)
        _ => print('named')
    match broken():
        Err(error) => log.last := error.reason
        _ => print('read')
    log.seen.append(log.last ?? IoReason.Closed)
    print(log.seen)
"""
VALUES_OUTPUT = """Other { errno: 5 } true true true
true
2 true true
mine
true
Kept { reason: Other { errno: 5 }, count: 1 }
NotFound true true true
true
1 true true
mine
true
Kept { reason: NotFound, count: 1 }
5
[NotFound, IsDirectory, InvalidArgument, Other { errno: 5 }]
"""

# try, catch, finally, a conversion to Error, and an error that a file gives after close.
FLOW = f"""import std.files.fs as fs
from std.files.io import IoError, IoReason
{_BROKEN}
fn closed() -> Result[None, IoError]:
    let file = try fs.temp_file()
    try file.close()
    try file.write('late')
    return Ok(None)
fn caught(which: int32) -> Result[int32, Error]:
    try:
        if which == 0:
            let text = try broken()
        if which == 1:
            try closed()
    catch IoError {{ reason: IoReason.Closed }}:
        print('closed')
    catch error:
        return Err(error)
    finally:
        print('end')
    return Ok(which)
fn show(error: Error) -> string:
    return match error:
        IoError {{ reason: IoReason.Other {{ errno }} }} => `system {{errno}}`
        IoError {{ reason }} => `{{reason}}`
        _ => error.message
fn main() -> Result[None, IoError]:
    for which in 0..3:
        match caught(which):
            Err(error) => print(show(error))
            Ok(value) => print(value)
    let text = try broken()
    return Ok(None)
"""
FLOW_OUTPUT = """end
system 5
closed
end
1
end
2
"""

# An error that ends an effectful function, one that an operation carries, and one that a clause returns.
EFFECTS = f"""import std.files.fs as fs
from std.files.io import IoError, IoReason
{_BROKEN}
effect Ask:
    fn fallback(error: IoError) -> Result[string, IoError]:
        ...
fn load() -> Result[string, IoError] & {{Ask}}:
    let first = broken()
    return match first:
        Err(error) => perform Ask.fallback(error)
        _ => first
fn twice() -> Result[string, IoError] & {{Ask}}:
    let one = load()
    print(one)
    let two = try load()
    return Ok(two)
fn main() -> None:
    let same = handle load():
        effect Ask.fallback(error) => resume Err(error)
    print(same)
    let stopped = handle twice():
        effect Ask.fallback(error) => abort Err(error)
    print(stopped)
    let other = handle twice():
        effect Ask.fallback(error) => resume Err(IoError {{ reason: IoReason.Closed, message: `{{error.reason}}` }})
    print(other)
"""
EFFECTS_OUTPUT = """Err(IoError { reason: Other { errno: 5 }, message: read_text '/proc/self/mem': Input/output error })
Err(IoError { reason: Other { errno: 5 }, message: read_text '/proc/self/mem': Input/output error })
Err(IoError { reason: Closed, message: Other { errno: 5 } })
Err(IoError { reason: Closed, message: Other { errno: 5 } })
"""

# Tasks, some cancelled or never awaited, and errors that cross from a worker by its result and by a channel.
TASKS = f"""import std.files.fs as fs
import std.files.io as io
import std.concurrent.worker as worker
from std.files.io import IoError, IoReason
from std.concurrent.worker import Sender, WorkerError
{_BROKEN}
fn job(which: int32) -> Result[string, IoError]:
    if which == 0:
        return broken()
    return fs.read_text('/no/file')
fn arrived(sent: Result[None, WorkerError]) -> None:
    match sent:
        Err(error) => print(error.message)
        _ => None
async fn send_all(out: Sender[IoReason]) -> None:
    for path in ['/proc/self/mem', '/no/file']:
        match await io.read_text(path):
            Err(error) => arrived(await worker.send(out, error.reason))
            _ => print('read')
    worker.close(out)
fn compare(reason: IoReason) -> None:
    let mine = IoReason.Other {{ errno: 5 }}
    print(`{{reason}} {{reason == mine}}`)
async fn read(path: string) -> Result[string, IoError]:
    return Ok(try await io.read_text(path))
async fn main() -> Result[None, WorkerError]:
    for path in ['/no/file', '/', '', '/dev/null']:
        print(await read(path))
    let shared = spawn(read('/no/file'))
    print(await shared)
    print(await shared)
    cancel(spawn(read('/no/file')))
    let ignored = await io.write_text('/no/dir/file', 'x', atomic=true)
    print(ignored)
    for which in 0..2:
        let started = try worker.spawn(job, which)
        let ended = try await worker.join(started)
        match ended:
            Err(error) => compare(error.reason)
            _ => print('read')
    let (sender_end, receiver) = try worker.channel[IoReason](1)
    let sender = try worker.spawn(send_all, sender_end)
    for _ in 0..2:
        match await worker.recv(receiver):
            Ok(reason) => compare(reason ?? IoReason.Closed)
            Err(error) => print(error.message)
    try await worker.join(sender)
    match worker.channel[int32](0):
        Err(error) => print(error.reason)
        _ => print('made')
    return Ok(None)
"""
TASKS_OUTPUT = """Err(IoError { reason: NotFound, message: read_text '/no/file': No such file or directory })
Err(IoError { reason: IsDirectory, message: read_text '/': Is a directory })
Err(IoError { reason: InvalidArgument, message: read_text '': Invalid argument })
Err(IoError { reason: InvalidArgument, message: read_text '/dev/null': Invalid argument })
Err(IoError { reason: NotFound, message: read_text '/no/file': No such file or directory })
Err(IoError { reason: NotFound, message: read_text '/no/file': No such file or directory })
Err(IoError { reason: NotFound, message: write_text '/no/dir/file': No such file or directory })
Other { errno: 5 } true
NotFound false
Other { errno: 5 } true
NotFound false
InvalidArgument
"""
