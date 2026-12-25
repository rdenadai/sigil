# The TAR format: each entry has a block of 512 bytes before its content, which fills up whole blocks.
module std.files.archive.tar

import std.formats.encoding as encoding
from std.files.archive.shared import ArchiveError, ArchiveReason, EntryKind, Found, GZIP, MOST_ENTRIES, PIECE, PLAIN
from std.files.archive.shared import Source
from std.files.archive.shared import at, damaged, failed, on_disk, part_of, put_all, read_exactly, smaller, tidy
from std.files.io import File

const BLOCK: int64 = 512
const LONGEST_NAME: int64 = 1048576
const NAME: int64 = 100
const LARGEST: int64 = 8589934591  # the largest number in 11 octal digits

# The headers of a file, one after the other. In a .tar.gz nobody can jump over the contents.
class Reader:
    pub source: Source
    pub file: File
    pub zipped: bool
    pub at: int64 = 0

    fn new(source: Source, file: File, zipped: bool):
        self.source = source
        self.file = file
        self.zipped = zipped

    pub fn block(self) -> Result[Option[list[byte]], ArchiveError]:
        if not self.zipped and self.at == self.source.length:
            return Ok(None)
        self.at += BLOCK
        return Ok(try read_exactly(self.file, BLOCK, self.source.path))

    pub fn text(self, size: int64) -> Result[list[byte], ArchiveError]:
        if size > LONGEST_NAME:
            return Err(damaged(`'{self.source.path}': a name is too long`))
        self.at += filled(size)
        let data = try read_exactly(self.file, filled(size), self.source.path)
        return Ok(part_of(data, 0, size))

    pub fn jump(self, size: int64) -> Result[None, ArchiveError]:
        let next = self.at + filled(size)
        if not self.zipped:
            if next > self.source.length:
                return Err(damaged(`'{self.source.path}': the end of the data is missing`))
            try on_disk(self.file.seek(next))
        else:
            try skip_bytes(self.file, filled(size), self.source.path)
        self.at := next
        return Ok(None)

export fn skip_bytes(file: File, count: int64, name: string) -> Result[None, ArchiveError]:
    let left = count
    loop left > 0:
        let piece = try on_disk(file.read(int32(smaller(PIECE, left))))
        if piece is list[byte]:
            left -= piece.len()
        else:
            return Err(damaged(`'{name}': the end of the data is missing`))
    return Ok(None)

fn filled(size: int64) -> int64:
    return (size + BLOCK - 1) // BLOCK * BLOCK

fn is_empty(block: list[byte]) -> bool:
    for value in block:
        if int64(value) != 0:
            return false
    return true

# What comes before an entry, and says more than its header can.
record Before:
    path: Option[string] = None
    target: Option[string] = None
    size: Option[int64] = None
    modified_ms: Option[int64] = None
    sparse: bool = false

# None when the file is no TAR
export fn read_tar(source: Source, zipped: bool) -> Result[Option[list[Found]], ArchiveError]:
    if not zipped and source.length < BLOCK:
        return Ok(None)
    if not zipped:
        try on_disk(source.file.seek(0))
    let reader = Reader(source, zipped ? try source.unzipped() : source.file, zipped)
    let found: list[Found] = []
    let places: map[string, int64] = {}
    let before = Before {}
    let first = true
    loop true:
        let read = try reader.block()
        if read is list[byte]:
            if is_empty(read):
                break
            if not has_right_sum(read):
                if first:
                    return Ok(None)
                return Err(damaged(`'{source.path}': a header is damaged`))
            first := false
            let size = before.size ?? octal(read, 124, 12)
            if size < 0 or size > 4611686018427387904:
                return Err(damaged(`'{source.path}': a size is wrong`))
            let letter = text_in(read, 156, 1)
            if letter == 'L' or letter == 'K':
                let text = text_in(try reader.text(size), 0, size)
                before := letter == 'L' ? Before { ...before, path: text } : Before { ...before, target: text }
            else if letter == 'x' or letter == 'X':
                before := more_of(try reader.text(size), before)
            else if letter == 'g':
                try reader.jump(size)
            else:
                if found.len() == MOST_ENTRIES:
                    return Err(failed(ArchiveReason.TooLarge, `'{source.path}' has more than {MOST_ENTRIES} entries`))
                let entry = entry_of(read, letter, size, before, reader, found, places)
                before := Before {}
                if entry.kind == EntryKind.File:
                    places.set(entry.path, found.len())
                found.append(entry)
                # The other kinds have no content, whatever the header says.
                if letter not in ['1', '2', '3', '4', '5', '6']:
                    try reader.jump(size)
        else:
            return Err(damaged(`'{source.path}': the end of the archive is missing`))
    if zipped:
        try read_out(reader.file)
    return Ok(found)

# The checksum of gzip comes at the end.
fn read_out(file: File) -> Result[None, ArchiveError]:
    loop true:
        if (try on_disk(file.read(int32(PIECE)))) is None:
            break
    return Ok(None)

fn entry_of(
    block: list[byte], letter: string, size: int64, before: Before, reader: Reader, known: list[Found],
    places: map[string, int64]
) -> Found:
    let short = text_in(block, 0, NAME)
    let start = text_in(block, 345, 155)
    let posix = text_in(block, 257, 6) == 'ustar' and at(block, 263) == 48
    let name = before.path ?? (posix and start != '' ? `{start}/{short}` : short)
    let target = before.target ?? text_in(block, 157, NAME)
    let modified = octal(block, 136, 12)
    let mode = octal(block, 100, 8)
    let entry = Found {
        path: tidy(name),
        kind: before.sparse ? EntryKind.Other : kind_of(letter, name),
        size: size,
        modified_ms: before.modified_ms ?? (modified < 0 or modified > LARGEST ? 0 : 1000 * modified),
        mode: mode < 0 ? -1 : int32(mode & 4095),
        target: target,
        start: reader.zipped ? 0 : reader.at,
        stored: reader.zipped ? reader.source.length : size,
        form: reader.zipped ? GZIP : PLAIN,
        skip: reader.zipped ? reader.at : 0
    }
    if letter != '1':
        return entry.kind == EntryKind.File ? entry : Found { ...entry, size: 0 }
    # A hard link is another name of a file that came before.
    if tidy(target) in places:
        let same = known.get(places.get(tidy(target), 0))
        return Found { ...same, path: entry.path, modified_ms: entry.modified_ms, mode: entry.mode }
    return Found { ...entry, kind: EntryKind.Other, size: 0 }

fn kind_of(letter: string, name: string) -> EntryKind:
    if letter == '5' or name.ends_with('/') and letter in ['', '0', '7']:
        return EntryKind.Folder
    if letter == '2':
        return EntryKind.Link
    return letter in ['', '0', '1', '7'] ? EntryKind.File : EntryKind.Other

fn text_in(data: list[byte], start: int64, size: int64) -> string:
    let end = start
    loop end < start + size and at(data, end) != 0:
        end += 1
    return encoding.from_utf8_lossy(part_of(data, start, end - start))

# Octal digits, or the bytes of the number after a first one of 128 or more. -1 for anything else.
fn octal(data: list[byte], start: int64, size: int64) -> int64:
    let found: int64 = 0
    if at(data, start) >= 128:
        for index in start + 1..start + size:
            if found >= 36028797018963968:
                return -1
            found := (found << 8) | at(data, index)
        return at(data, start) == 128 ? found : -1
    for index in start..start + size:
        let value = at(data, index)
        if 48 <= value <= 55:
            found := found * 8 + value - 48
        else if value != 0 and value != 32:
            return -1
        else if found > 0:
            break
    return found

fn has_right_sum(block: list[byte]) -> bool:
    let sum = sum_of(block)
    let stated = octal(block, 148, 8)
    if stated == sum:
        return true
    # Some old programs took the bytes as numbers from -128 to 127.
    for index in 0..BLOCK:
        if at(block, index) >= 128 and (index < 148 or index >= 156):
            sum -= 256
    return stated == sum

# The field of the sum itself counts as spaces.
fn sum_of(block: list[byte]) -> int64:
    let sum: int64 = 256
    for index in 0..BLOCK:
        if index < 148 or index >= 156:
            sum += at(block, index)
    return sum

# The lines `size name=value` of an entry of the kind x. A line that is wrong ends them.
fn more_of(data: list[byte], known: Before) -> Before:
    let found = known
    let begin: int64 = 0
    loop begin < data.len():
        let size: int64 = 0
        let next = begin
        loop next < data.len() and 48 <= at(data, next) <= 57 and size < LONGEST_NAME:
            size := size * 10 + at(data, next) - 48
            next += 1
        if next >= data.len() or at(data, next) != 32 or size < next - begin + 2 or size > data.len() - begin:
            break
        let start = next + 1
        let end = begin + size - 1
        let equals = start
        loop equals < end and at(data, equals) != 61:
            equals += 1
        if equals == end:
            break
        let name = encoding.from_utf8_lossy(part_of(data, start, equals - start))
        let value = part_of(data, equals + 1, end - equals - 1)
        begin += size
        found := match name:
            'path' => Before { ...found, path: encoding.from_utf8_lossy(value) }
            'linkpath' => Before { ...found, target: encoding.from_utf8_lossy(value) }
            'size' => Before { ...found, size: decimal(value) }
            'mtime' => Before { ...found, modified_ms: moment(value) }
            _ => name.starts_with('GNU.sparse') ? Before { ...found, sparse: true } : found
    return found

# -1 for a text that is no number
fn decimal(data: list[byte]) -> int64:
    let found: int64 = 0
    for digit in data:
        let value = int64(digit)
        if value < 48 or value > 57 or found > 922337203685477579:
            return -1
        found := found * 10 + value - 48
    return data.len() == 0 ? -1 : found

# Seconds with a fraction, such as 1700000000.25, or None
fn moment(data: list[byte]) -> Option[int64]:
    let size: int64 = 0
    loop size < data.len() and at(data, size) != 46:
        size += 1
    let seconds = decimal(part_of(data, 0, size))
    if seconds < 0 or seconds > 253402300799:
        return None
    let digits: list[byte] = []
    for index in size + 1..size + 4:
        digits.append(index < data.len() ? data.get(index) : byte(48))
    let rest = decimal(digits)
    return 1000 * seconds + (rest < 0 ? 0 : rest)

# Writing

export record NewTarEntry:
    path: string  # with a '/' at the end for a folder
    kind: EntryKind
    mode: int64
    modified_ms: int64
    size: int64 = 0
    target: string = ''

export fn header_of(entry: NewTarEntry) -> list[byte]:
    let out: list[byte] = []
    let more = ''
    if not fits(entry.path):
        more := `{more}{line_of('path', entry.path)}`
    if not fits(entry.target):
        more := `{more}{line_of('linkpath', entry.target)}`
    if entry.size > LARGEST:
        more := `{more}{line_of('size', string(entry.size))}`
    if more != '':
        let data = encoding.utf8(more)
        put_all(out, block_of('more', 'x', '', 420, 0, data.len()))
        put_all(out, data)
        put_all(out, padding(data.len()))
    let letter = match entry.kind:
        EntryKind.Folder => '5'
        EntryKind.Link => '2'
        _ => '0'
    put_all(out, block_of(entry.path, letter, entry.target, entry.mode, entry.modified_ms // 1000, entry.size))
    return out

fn fits(text: string) -> bool:
    let data = encoding.utf8(text)
    for value in data:
        if int64(value) >= 128:
            return false
    return data.len() <= NAME

# The size at the start of the line counts its own digits too.
fn line_of(name: string, value: string) -> string:
    let rest = ` {name}={value}\n`
    let bytes = encoding.utf8(rest).len()
    let size = bytes + string(bytes).len()
    if string(size).len() != string(bytes).len():
        size += 1
    return `{size}{rest}`

fn block_of(path: string, letter: string, target: string, mode: int64, seconds: int64, size: int64) -> list[byte]:
    let block: list[byte] = []
    put_text(block, path, NAME)
    put_octal(block, mode, 8)
    put_octal(block, 0, 8)
    put_octal(block, 0, 8)
    put_octal(block, size > LARGEST ? 0 : size, 12)
    put_octal(block, seconds < 0 or seconds > LARGEST ? 0 : seconds, 12)
    put_text(block, '        ', 8)
    put_text(block, letter, 1)
    put_text(block, target, NAME)
    put_text(block, 'ustar', 6)
    put_text(block, '00', 2)
    put_text(block, '', BLOCK - block.len())
    let sum = sum_of(block)
    for index in 0..6:
        block.set(148 + index, byte(48 + ((sum >> int64(3 * (5 - index))) & 7)))
    block.set(154, byte(0))
    return block

fn put_text(out: list[byte], text: string, size: int64) -> None:
    let data = encoding.utf8(text)
    for index in 0..size:
        out.append(index < data.len() ? data.get(index) : byte(0))

# The digits and a 0 at their end
fn put_octal(out: list[byte], value: int64, size: int64) -> None:
    for index in 0..size - 1:
        out.append(byte(48 + ((value >> (3 * (size - 2 - index))) & 7)))
    out.append(byte(0))

export fn padding(size: int64) -> list[byte]:
    return zeros(filled(size) - size)

export fn zeros(count: int64) -> list[byte]:
    let found: list[byte] = []
    for _ in 0..count:
        found.append(byte(0))
    return found
