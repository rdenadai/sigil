# Write a ZIP and a TAR, look inside, take one entry, and unpack all of them.

import std.files.archive as archive
import std.files.fs as fs
import std.files.path as path
from std.files.archive import ArchiveError

fn told(result: Result[None, ArchiveError]) -> string:
    return match result:
        Ok(_) => 'unpacked'
        Err(error) => string(error.reason)

fn main() -> Result[None, Error]:
    let folder = try fs.temp_dir()
    try fs.make_dir(path.join(folder, 'data'))
    try fs.write_text(path.join(folder, 'data/sales.csv'), 'day,total\n1,10\n')

    for name in ['report.zip', 'report.tar.gz']:
        let place = path.join(folder, name)
        let out = try archive.create(place)
        try out.add(path.join(folder, 'data'), name='data')
        try out.add_text('README.txt', 'Sales of December')
        try out.close()

        let report = try archive.open(place)
        for entry in report.entries():
            print(`{entry.kind} {entry.path} {entry.size}`)
        print(try report.read_text('README.txt'))
        let target = path.join(folder, `{name}.out`)
        print(told(report.extract_to(target, limit=10)))
        print(told(report.extract_to(target)))
        print(told(report.extract_to(target)))
        print(told(report.extract_to(target, overwrite=true)))
        print(try fs.read_text(path.join(target, 'data/sales.csv')))

    # An entry can be larger than the memory: its File gives one line after the other.
    let report = try archive.open(path.join(folder, 'report.zip'))
    let sales = try report.open_file('data/sales.csv')
    print(try sales.read_line())

    try fs.remove_dir(folder, recursive=true)
    return Ok(None)
