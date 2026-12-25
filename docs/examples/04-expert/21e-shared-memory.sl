# Shared memory with std.system.shared: two processes use the same bytes, without a copy.
# This program starts itself again as two workers. Each finds the buffer by name,
# adds a part of the numbers, and puts its sum into a total that both share.

import std.system.env as env
import std.files.io as io
import std.system.process as process
import std.system.shared as shared
from std.system.process import ProcessError
from std.system.shared import SharedError

const COUNT: int64 = 1000
# Where each part starts in the buffer, in bytes.
const TOTAL: int64 = 0
const NUMBERS: int64 = 8

# A worker adds every second number, from `first` on.
fn work(name: string, first: int64) -> Result[None, SharedError]:
    let buffer = try shared.open(name)
    let sum: int64 = 0
    let index = first
    loop index < COUNT:
        sum += shared.get_i64(buffer, NUMBERS + index * 8)
        index += 2
    # The other worker adds to the same total, maybe right now.
    shared.atomic_add_i64(buffer, TOTAL, sum)
    return Ok(None)

fn start_worker(name: string, first: string) -> Task[Result[process.ProcessResult, ProcessError]]:
    return process.run('/proc/self/exe', [name, first])

async fn main() -> Result[None, SharedError]:
    let arguments = env.args()
    if arguments.len() == 2:
        return work(arguments.get(0), arguments.get(1) == '0' ? 0 : 1)

    # Names are common to the whole system, so this one holds the id of the process.
    let name = `sigil-example.{process.id()}`
    let buffer = try shared.create(name, NUMBERS + COUNT * 8)
    for i in range(COUNT):
        shared.set_i64(buffer, NUMBERS + i * 8, i + 1)

    let even = spawn(start_worker(name, '0'))
    let odd = spawn(start_worker(name, '1'))
    for ended in [await even, await odd]:
        match ended:
            Ok(result) => print(process.success(result.status))
            Err(error) => print(error.message)
            _ => print('unreachable')

    # The name goes away; the bytes stay until this program lets go of the buffer.
    try shared.unlink(name)
    print(shared.atomic_load_i64(buffer, TOTAL))

    match shared.open(name):
        Err(error) => print(error.reason)
        _ => print('still there')
    return Ok(None)
