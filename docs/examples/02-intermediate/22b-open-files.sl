# Open files, memory buffers, and functions that take either one

import std.files.fs as fs
import std.files.io as io
from std.files.io import IoError, Reader, Writer

fn report(out: Writer, rows: list[string]) -> Result[None, IoError]:
    for row in rows:
        try out.write(`- {row}\n`)
    return out.flush()

fn count(source: Reader) -> Result[int32, IoError]:
    let total = 0
    loop:
        let line = try source.read_line()
        if line is None:
            break
        total += 1
    return Ok(total)

fn main() -> Result[None, IoError]:
    let path = 'example-open-files.txt'
    let rows = ['milk', 'bread', 'coffee']

    # The same function writes to a file, to memory, and to the terminal.
    let file = try fs.create(path)
    try report(file, rows)
    try file.close()
    let memory = io.buffer()
    try report(memory, rows)
    try report(io.stdout(), rows)
    print((try memory.text()) == (try fs.read_text(path)))

    # An edited file reads and writes at one position.
    let edit = try fs.edit(path)
    print((try edit.read_line()) ?? '')
    try edit.seek(2)
    try edit.write('MILK')
    try edit.seek(try edit.size())
    try edit.write_line('- tea')
    try edit.close()

    # This file closes itself when nothing refers to it.
    print(try count(try fs.open(path)))
    print(try fs.read_text(path))
    return fs.remove(path)
