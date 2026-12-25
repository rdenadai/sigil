"""Native tests of std.files.gzip, with Python as the other side. Coverage program: docs/examples/02-intermediate/31-gzip.sl."""

from __future__ import annotations

import gzip
import random
import zlib
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

HEAD = """
import std.formats.encoding as encoding
import std.files.fs as fs
import std.files.gzip as gzip
import std.files.io as io
import std.chrono.time as time

fn told[T](result: Result[T, gzip.GzipError]) -> string:
    return match result:
        Ok(value) => 'Ok'
        Err(error) => `{error.reason}: {error.message}`

fn failure[T](result: Result[T, io.IoError]) -> string:
    return match result:
        Ok(value) => 'Ok'
        Err(error) => `{error.reason}: {error.message}`

fn put(all_of: list[byte], more: list[byte]) -> None:
    for value in more:
        all_of.append(value)

"""
DAMAGED = "the data is damaged, or it is not in the gzip format"
CUT = "the end of the data is missing"


def main(body: str) -> str:
    lines = "\n".join(f"    {line}" if line else line for line in body.strip("\n").splitlines())
    return f"{HEAD}fn main() -> Result[None, Error]:\n{lines}\n    return Ok(None)\n"


def contents() -> dict[str, bytes]:
    noise = random.Random(7)
    return {
        "empty": b"",
        "one": b"x",
        "text": "olá, mundo\n".encode() * 5000,
        "noise": noise.randbytes(300_001),
        # Its compressed form fills no block of the output, and its content fills very many.
        "zeros": bytes(5_000_000),
    }


def test_python_reads_what_sigil_writes_and_back(tmp_path: Path) -> None:
    names = contents()
    for name, data in names.items():
        (tmp_path / name).write_bytes(data)
        with gzip.open(tmp_path / f"{name}.python.gz", "wb", compresslevel=9) as file:  # It has a name and a time.
            file.write(data)
    body = f"""
for name in {[f"{tmp_path}/{name}" for name in names]}:
    let data = try fs.read_bytes(name)
    for level in [1, 6, 9]:
        try fs.write_bytes(`{{name}}.{{level}}.gz`, gzip.compress(data, level))
    print((try gzip.decompress(try fs.read_bytes(`{{name}}.python.gz`))) == data)
    let packed = try gzip.open(`{{name}}.python.gz`)
    print((try packed.read_bytes()) == data)
    let out = try gzip.create(`{{name}}.file.gz`)
    try out.write_bytes(data)
    try out.close()
"""
    run_with_asan(tmp_path, main(body), "true\n" * 2 * len(names))
    for name, data in names.items():
        for form in ("1", "6", "9", "file"):
            packed = (tmp_path / f"{name}.{form}.gz").read_bytes()
            assert gzip.decompress(packed) == data, (name, form)
            assert packed[3:8] == bytes(5), "a name or a time would make the same data differ"
    assert (tmp_path / "text.9.gz").stat().st_size < (tmp_path / "text.1.gz").stat().st_size


def test_data_that_is_cut_or_changed_is_never_right(tmp_path: Path) -> None:
    data = b"The quick brown fox jumps over the lazy dog. " * 3
    (tmp_path / "data.gz").write_bytes(gzip.compress(data, mtime=0))
    # The header does not say what these bytes mean: a flag for text, a time, the level, and the system.
    unchecked = {3, 4, 5, 6, 7, 8, 9}
    source = main(f"""
let packed = try fs.read_bytes('{tmp_path}/data.gz')
let part: list[byte] = []
let unzip = gzip.Decompressor()
let plain: list[byte] = []
for value in packed:
    let cut = told(gzip.decompress(part))
    if cut != 'Incomplete: {CUT}':
        print(cut)
    print(told(unzip.finish()) == cut)
    put(plain, try unzip.add([value]))
    part.append(value)
print(told(unzip.finish()))
print(encoding.from_utf8_lossy(plain))
for place in 0..packed.len():
    let changed = packed.clone()
    changed.set(place, byte(int32(packed.get(place)) ^ 1))
    if told(gzip.decompress(changed)) == 'Ok':
        print(place)
""")
    size = (tmp_path / "data.gz").stat().st_size
    allowed = "".join(f"{place}\n" for place in sorted(unchecked))
    run_with_asan(tmp_path, source, "true\n" * size + f"Ok\n{data.decode()}\n{allowed}")


def test_parts_padding_and_rubbish(tmp_path: Path) -> None:
    parts = gzip.compress(b"one ") + gzip.compress(b"") + gzip.compress(b"two")
    (tmp_path / "parts.gz").write_bytes(parts)
    (tmp_path / "padded.gz").write_bytes(parts + bytes(70_000))
    (tmp_path / "rubbish.gz").write_bytes(parts + b"rubbish")
    (tmp_path / "zlib.gz").write_bytes(zlib.compress(b"one"))
    (tmp_path / "text.gz").write_bytes(b"This is only a text.")
    (tmp_path / "empty.gz").write_bytes(b"")
    body = f"""
for name in ['parts', 'padded', 'rubbish', 'zlib', 'text', 'empty']:
    let path = `{tmp_path}/{{name}}.gz`
    match gzip.decompress(try fs.read_bytes(path)):
        Ok(plain) => print(encoding.from_utf8_lossy(plain))
        Err(error) => print(error.reason)
    let file = try gzip.open(path)
    match file.read_text():
        Ok(plain) => print(plain)
        Err(error) => print(`{{error.reason}} {{error.message.split(': ').get(1)}}`)
"""
    damaged = f"Damaged\nInvalidData {DAMAGED}\n"
    run_with_asan(
        tmp_path,
        main(body),
        "one two\n" * 4 + damaged * 3 + "Incomplete\nInvalidData the end of the data is missing\n",
    )


def test_a_bomb_stops_at_the_limit(tmp_path: Path) -> None:
    packer = zlib.compressobj(9, zlib.DEFLATED, 31)
    with (tmp_path / "bomb.gz").open("wb") as file:
        for _ in range(300):
            file.write(packer.compress(bytes(1 << 20)))
        file.write(packer.flush())
    body = f"""
let bomb = try fs.read_bytes('{tmp_path}/bomb.gz')
print(told(gzip.decompress(bomb)))
let small = gzip.compress([byte(1), byte(2), byte(3)])
print(told(gzip.decompress(small, limit=3)))
print(told(gzip.decompress(small, limit=2)))
print(told(gzip.decompress(gzip.compress([]), limit=0)))
let unzip = gzip.Decompressor(limit=5)
print((try unzip.add(small)).len())
print(told(unzip.add(small)))
print(told(unzip.add(small)))
print(told(unzip.finish()))
"""
    result = run_program(tmp_path, main(body))
    assert result.stdout == (
        "TooLarge: the data has more than 100000000 bytes inside\nOk\n"
        "TooLarge: the data has more than 2 bytes inside\nOk\n3\n"
        + "TooLarge: the data has more than 5 bytes inside\n"
        * 3
    ), result.stderr


def test_a_file_behaves_like_another_one(tmp_path: Path) -> None:
    text = "".join(f"line {number}\r\n" for number in range(20_000)) + "last"
    with gzip.open(tmp_path / "in.gz", "wb") as file:
        file.write(text.encode())
    body = f"""
let file = try gzip.open('{tmp_path}/in.gz')
print(try file.read_line())
print(try file.read(4))
let count = 0
loop true:
    let line = try file.read_line()
    if line is None:
        break
    count += 1
print(count)
print(try file.read(1))
print(failure(file.write('x')))
print(failure(file.seek(0)))
print(failure(file.position()))
print(failure(file.size()))
print(file.is_terminal())
try file.close()
print(failure(file.read(1)))
print(failure(file.seek(0)))

let out = try gzip.create('{tmp_path}/out.gz', level=1)
for number in 0..20000:
    try out.write_line(`line {{number}}`)
try out.flush()
print(failure(out.truncate(0)))
print(failure(out.sync()))
print(failure(out.read(1)))
if true:
    # It is complete also when the last reference goes away.
    let dropped = try gzip.create('{tmp_path}/dropped.gz')
    try dropped.write('dropped')
print(failure(gzip.open('{tmp_path}/missing.gz')))
print(failure(gzip.open('{tmp_path}')))
try out.close()
"""
    layered = "not for a compressed file"
    run_with_asan(
        tmp_path,
        main(body),
        "line 0\n[108, 105, 110, 101]\n20000\nNone\n"
        f"InvalidArgument: write '{tmp_path}/in.gz': not open for writing\n"
        f"InvalidArgument: seek '{tmp_path}/in.gz': {layered}\n"
        f"InvalidArgument: position '{tmp_path}/in.gz': {layered}\n"
        f"InvalidArgument: size '{tmp_path}/in.gz': {layered}\nfalse\n"
        f"Closed: read '{tmp_path}/in.gz': the file is closed\n"
        f"Closed: seek '{tmp_path}/in.gz': the file is closed\n"
        f"InvalidArgument: truncate '{tmp_path}/out.gz': {layered}\n"
        f"InvalidArgument: sync '{tmp_path}/out.gz': {layered}\n"
        f"InvalidArgument: read '{tmp_path}/out.gz': not open for reading\n"
        f"NotFound: open '{tmp_path}/missing.gz': No such file or directory\n"
        f"IsDirectory: open '{tmp_path}': Is a directory\n",
    )
    assert gzip.decompress((tmp_path / "out.gz").read_bytes()).decode() == "".join(f"line {n}\n" for n in range(20_000))
    assert gzip.decompress((tmp_path / "dropped.gz").read_bytes()) == b"dropped"


def test_a_file_gives_what_comes_before_the_damage(tmp_path: Path) -> None:
    text = "".join(f"line {number}\n" for number in range(50_000)).encode()
    whole = gzip.compress(text)
    (tmp_path / "cut.gz").write_bytes(whole[:-9])
    (tmp_path / "sum.gz").write_bytes(whole[:-8] + b"\0\0\0\0" + whole[-4:])
    body = f"""
for name in ['cut', 'sum']:
    let file = try gzip.open(`{tmp_path}/{{name}}.gz`)
    let count = 0
    let end = 'none'
    loop end == 'none':
        match file.read_line():
            Ok(line) => count += 1
            Err(error) => end := `{{error.reason}}`
    print(count > 40000)
    print(end)
    print(failure(file.read(1)))
"""
    result = run_program(tmp_path, main(body))
    assert result.returncode != 0 or result.stdout, result.stderr
    assert result.stdout == (
        f"true\nInvalidData\nInvalidData: read '{tmp_path}/cut.gz': the end of the data is missing\n"
        f"true\nInvalidData\nInvalidData: read '{tmp_path}/sum.gz': {DAMAGED}\n"
    ), result.stderr


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="this system has no full device")
def test_a_full_disk_is_an_error_of_the_file(tmp_path: Path) -> None:
    body = """
let out = try gzip.create('/dev/full')
print(failure(out.write('x')))
print(failure(out.close()))
let large = try gzip.create('/dev/full', level=1)
let text = 'a'
for number in 0..200000:
    text := `{number}`
    if failure(large.write(text)) != 'Ok':
        print('stopped')
        break
print(failure(large.close()))
"""
    space = "NoSpace: close '/dev/full': No space left on device\n"
    run_with_asan(tmp_path, main(body), f"Ok\n{space}stopped\n{space}")


def test_async_code_can_use_the_pieces(tmp_path: Path) -> None:
    source = f"""{HEAD}
async fn endless(zip: gzip.Compressor) -> None:
    loop true:
        zip.add(encoding.utf8('more'))
        await time.sleep(time.milliseconds(1))

async fn main() -> Result[None, Error]:
    let zip = gzip.Compressor(level=9)
    let unzip = gzip.Decompressor()
    let plain: list[byte] = []
    for number in 0..300:
        put(plain, try unzip.add(zip.add(encoding.utf8(`{{number}} `))))
        if number == 150:
            put(plain, try unzip.add(zip.finish()))
            try unzip.finish()
    put(plain, try unzip.add(zip.finish()))
    try unzip.finish()
    print(encoding.from_utf8_lossy(plain).len())
    let task = spawn(endless(gzip.Compressor()))
    await time.sleep(time.milliseconds(10))
    cancel(task)
    print(told(unzip.finish()))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, f"{sum(len(f'{n} ') for n in range(300))}\nOk\n")
