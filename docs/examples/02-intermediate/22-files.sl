# Files: whole-file calls, directories, and errors as values

import std.fs as fs
from std.io import IoError

fn report(path: string) -> string:
    return match fs.read_text(path):
        Err(error) => error.code
        _ => 'readable'

fn main() -> Result[None, IoError]:
    let folder = 'build/example-files'
    let notes = `{folder}/notes.txt`

    try fs.make_dir(folder, parents=true)
    try fs.write_text(notes, 'milk\nbread\n')
    try fs.append_text(notes, 'coffee\n')
    for line in try fs.read_lines(notes):
        print(line)

    print(try fs.list_dir(folder))
    let details = try fs.info(notes)
    print(`{details.kind} of {details.size} bytes`)

    try fs.rename(notes, `{folder}/list.txt`)
    print(fs.exists(notes))
    print(report(notes))

    try fs.remove(`{folder}/list.txt`)
    try fs.remove_dir(folder)
    return Ok(None)
