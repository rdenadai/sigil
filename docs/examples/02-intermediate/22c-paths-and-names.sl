# Paths, patterns, atomic writes, and temporary files

import std.files.fs as fs
import std.files.path as path
from std.files.io import IoError

fn fill(box: string) -> Result[None, IoError]:
    let notes = path.join(box, 'notes')
    try fs.make_dir(notes)
    # A reader of this file sees the old text or the new one, never a part.
    try fs.write_text(path.join(notes, 'today.md'), 'milk', atomic=true)
    try fs.copy(path.join(notes, 'today.md'), path.join(notes, 'old.md'))
    return fs.make_link('notes/today.md', path.join(box, 'current'))

fn main() -> Result[None, IoError]:
    # std.files.path works on text only.
    print(path.name('/data/report.tar.gz'))
    print(path.stem('/data/report.tar.gz'))
    print(path.with_extension('notes/today.txt', '.md'))
    print(path.normalize('a/./b/../c'))
    print(path.relative('/data/in/a.csv', '/data/out') ?? 'unknown')
    print(path.matches('report.csv', '*.[ct]sv'))

    let box = try fs.temp_dir()
    try fill(box)
    for found in try fs.walk(box):
        print(path.relative(found, box) ?? found)
    for found in try fs.glob(`{box}/**/*.md`):
        print(path.name(found))
    print(try fs.read_link(path.join(box, 'current')))
    print(try fs.read_text(path.join(box, 'current')))

    # This file has no name, and disappears when nothing refers to it.
    let scratch = try fs.temp_file()
    try scratch.write('gone soon')
    print(try scratch.size())
    return fs.remove_dir(box, recursive=true)
