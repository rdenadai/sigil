# What the two formats of std.files.archive share.
module std.files.archive.shared

import std.formats.encoding as encoding
from std.files.io import File, IoError, IoReason

export enum ArchiveReason:
    NotAnArchive
    Damaged
    Unsafe
    TooLarge
    WrongPassword
    NotFound
    AlreadyExists
    Other

export record ArchiveError:
    reason: ArchiveReason
    message: string

export enum EntryKind:
    File
    Folder
    Link
    Other

# How the bytes of an entry are packed, and what checks them; src/runtime/std/files/archive.c has the same numbers.
export const PLAIN: int32 = 0
export const DEFLATE: int32 = 1
export const GZIP: int32 = 2
export const NOT_SUPPORTED: int32 = -1
export const CHECK_END: int64 = -2
export const NO_LOCK: int32 = 0
export const OLD_LOCK: int32 = 4

# An entry, and where its content is. `start` counts from the start of the file, for a ZIP to the header that is before
# the content. `skip` counts the unpacked bytes of a .tar.gz.
export record Found:
    path: string
    kind: EntryKind
    size: int64
    modified_ms: int64
    mode: int32 = -1  # -1 when the archive does not say it
    target: string = ''
    start: int64 = 0
    stored: int64 = 0
    form: int32 = 0
    skip: int64 = 0
    crc: int64 = -1  # -1 when nothing checks the content
    lock: int32 = 0
    check: byte = byte(0)

# More entries than this do not fit in memory, and no honest archive has them.
export const MOST_ENTRIES: int64 = 1000000
export const PIECE: int64 = 65536

export fn failed(reason: ArchiveReason, message: string) -> ArchiveError:
    return ArchiveError { reason: reason, message: message }

export fn damaged(message: string) -> ArchiveError:
    return failed(ArchiveReason.Damaged, message)

export fn from_disk(error: IoError) -> ArchiveError:
    let reason = match error.reason:
        IoReason.NotFound => ArchiveReason.NotFound
        IoReason.AlreadyExists => ArchiveReason.AlreadyExists
        IoReason.InvalidData => ArchiveReason.Damaged
        _ => ArchiveReason.Other
    return failed(reason, error.message)

export fn on_disk[T](result: Result[T, IoError]) -> Result[T, ArchiveError]:
    return match result:
        Ok(value) => Ok(value)
        Err(error) => Err(from_disk(error))

# The file of an archive.
export class Source:
    source: FileHandle
    pub file: File
    pub path: string
    pub length: int64
    pub end: int64 = 0  # where the entries end

    fn new(source: FileHandle, file: File, path: string, length: int64):
        self.source = source
        self.file = file
        self.path = path
        self.length = length

    pub fn read_at(self, start: int64, count: int64) -> Result[list[byte], ArchiveError]:
        if start < 0 or count < 0 or start > self.length - count:
            return Err(damaged(`'{self.path}': the end of the data is missing`))
        try on_disk(self.file.seek(start))
        return read_exactly(self.file, count, self.path)

    # `found` with the start of its content
    pub fn content(self, found: Found, password: string) -> Result[File, ArchiveError]:
        if found.form == NOT_SUPPORTED:
            let message = `'{found.path}' has a compression or an encryption that is not supported`
            return Err(failed(ArchiveReason.Other, message))
        if found.lock != NO_LOCK and password == '':
            return Err(failed(ArchiveReason.WrongPassword, `'{found.path}' needs a password`))
        let opened = open_part(
            self.source, `{self.path}/{found.path}`, found.start, found.stored, found.form, found.skip, found.size,
            found.crc, found.lock, password, found.check
        )
        return match opened:
            Ok(source) => Ok(File(source))
            Err(error) => Err(not_opened(error, found.path))

    # All the bytes inside a gzip file
    pub fn unzipped(self) -> Result[File, ArchiveError]:
        let whole = Found {
            path: '', kind: EntryKind.File, size: -1, modified_ms: 0, stored: self.length, form: GZIP
        }
        return self.content(whole, '')

# The only thing that std/files/archive.c refuses with this reason is the password.
fn not_opened(error: IoError, path: string) -> ArchiveError:
    if error.reason == IoReason.PermissionDenied:
        return failed(ArchiveReason.WrongPassword, `the password of '{path}' is wrong`)
    return from_disk(error)

export fn source_of(path: string) -> Result[Source, ArchiveError]:
    let source = try on_disk(open_file(path, 0))
    let file = File(source)
    return Ok(Source(source, file, path, try on_disk(file.size())))

# A new file, which compresses with gzip when `level` is not -1.
export fn target_of(path: string, level: int32) -> Result[File, ArchiveError]:
    let source = try on_disk(open_file(path, 1))
    if level >= 0:
        layer(source, level)
    return Ok(File(source))

export fn read_exactly(file: File, count: int64, name: string) -> Result[list[byte], ArchiveError]:
    let found: list[byte] = []
    loop found.len() < count:
        let piece = try on_disk(file.read(int32(smaller(PIECE, count - found.len()))))
        if piece is list[byte]:
            if found.len() == 0 and piece.len() == count:
                return Ok(piece)
            put_all(found, piece)
        else:
            return Err(damaged(`'{name}': the end of the data is missing`))
    return Ok(found)

export fn smaller(first: int64, second: int64) -> int64:
    return first < second ? first : second

# The content of an entry on its way into a ZIP.
export class Packed:
    packer: Packer

    fn new(packer: Packer):
        self.packer = packer

    pub fn add(self, data: list[byte], last: bool) -> list[byte]:
        return pack(self.packer, data, last)

    pub fn crc(self) -> int64:
        return packer_crc(self.packer)

# Level 0 only stores, and 16 random bytes ask for AES.
export fn packed(level: int32, password: string, salt: list[byte]) -> Packed:
    return Packed(packer_new(level, password, salt))

export fn has_cryptography() -> bool:
    return can_lock()

# Paths

const NUL = encoding.from_utf8_lossy([byte(0)])

# The path with one '/' between its parts and none at its end. A '..' stays, so that the checks see it.
export fn tidy(path: string) -> string:
    let kept: list[string] = []
    for part in path.split('/'):
        if part != '' and part != '.':
            kept.append(part)
    let found = joined(kept)
    if path.starts_with('/'):
        return `/{found}`
    return found == '' ? '.' : found

export fn joined(parts: list[string]) -> string:
    let found = ''
    for part in parts:
        found := found == '' ? part : `{found}/{part}`
    return found

# Whether the path stays inside of the folder where it starts, when no link is in the way.
export fn stays_inside(path: string) -> bool:
    return path != '' and not path.starts_with('/') and '..' not in path.split('/') and not path.contains(NUL)

# Bytes. The least significant comes first in a ZIP.

export fn at(data: list[byte], index: int64) -> int64:
    return int64(data.get(index))

export fn number(data: list[byte], at: int64, count: int64) -> int64:
    let found: int64 = 0
    for index in 0..count:
        found := found | (int64(data.get(at + index)) << (8 * index))
    return found

export fn put(out: list[byte], value: int64, count: int64) -> None:
    for index in 0..count:
        out.append(byte((value >> (8 * index)) & 255))

export fn put_all(out: list[byte], more: list[byte]) -> None:
    for value in more:
        out.append(value)

export fn part_of(data: list[byte], start: int64, count: int64) -> list[byte]:
    let found: list[byte] = []
    for index in start..start + count:
        found.append(data.get(index))
    return found
