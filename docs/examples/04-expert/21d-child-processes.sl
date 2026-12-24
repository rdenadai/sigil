# Child processes with std.process: run a program and keep its output, talk to one
# through pipes, and stop one that runs too long. There is no shell: the arguments
# are a list, so no value is ever read as a command.

import std.io as io
import std.process as process
from std.process import Pipe, ProcessError

async fn main() -> Result[None, ProcessError]:
    # run waits for the child and keeps what it wrote.
    let listed = try await process.run('printf', ['%s\n', 'one', 'two'])
    print(io.decode_utf8(listed.stdout).trim())
    print(process.success(listed.status))

    # A child that fails is still Ok: its status says how it ended.
    let failed = try await process.run('sh', ['-c', 'echo oops >&2; exit 3'])
    print(`exit {failed.status.code ?? -1}: {io.decode_utf8(failed.stderr).trim()}`)

    # Bytes for the child to read, and a variable of its own.
    let counted = try await process.run('sh', ['-c', 'wc -l; echo $GREETING'], env={'GREETING': 'hi'}, input=io.encode_utf8('a\nb\nc\n'))
    print(io.decode_utf8(counted.stdout).trim())

    # start returns once the child runs; its pipes carry bytes both ways.
    let child = try await process.start('cat', stdin='pipe', stdout='pipe')
    let input = process.stdin(child)
    if input is Pipe:
        try await process.write(input, io.encode_utf8('ping'))
        try await process.close(input)
    let output = process.stdout(child)
    if output is Pipe:
        let reply = try await process.read(output, 100)
        print(io.decode_utf8(reply ?? []))
    print(process.success(try await process.wait(child)))

    # A child that runs too long gets a signal.
    let sleeper = try await process.start('sleep', ['30'])
    try process.kill(sleeper, process.SIGTERM)
    let stopped = try await process.wait(sleeper)
    print(`signal {stopped.signal ?? 0}`)

    # A program that does not exist is an error of the start.
    match await process.run('no-such-program'):
        Err(error) => print(error.reason)
        _ => print('started')
    return Ok(None)
