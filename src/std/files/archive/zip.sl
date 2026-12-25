# The ZIP format: the list of the entries at the end of the file, and the headers before each content.
module std.files.archive.zip

import std.formats.encoding as encoding
from std.files.archive.shared import ArchiveError, ArchiveReason, CHECK_END, DEFLATE, EntryKind, Found, MOST_ENTRIES
from std.files.archive.shared import NO_LOCK, NOT_SUPPORTED, OLD_LOCK, PLAIN, Source
from std.files.archive.shared import damaged, failed, number, part_of, put, put_all, smaller, tidy
from std.chrono.date.zones import civil, clock_seconds, days_to, DAY

const LOCAL_MARK: int64 = 67324752  # 'PK' and the bytes 3 and 4
const ENTRY_MARK: int64 = 33639248  # 1 and 2
const END_MARK: int64 = 101010256  # 5 and 6
const LARGE_END_MARK: int64 = 101075792  # 6 and 6
const LARGE_PLACE_MARK: int64 = 117853008  # 6 and 7
const END_SIZE: int64 = 22
const LARGE_END_SIZE: int64 = 56
const LARGE_PLACE_SIZE: int64 = 20
const ENTRY_SIZE: int64 = 46
const LOCAL_SIZE: int64 = 30
const LARGE: int64 = 4294967295  # a number that is in the extra data instead
const MANY: int64 = 65535

const HIDDEN: int64 = 1  # the bits of the flags
const CRC_AFTER: int64 = 8
const STRONG: int64 = 64
const UTF8: int64 = 2048
const HIDDEN_NAMES: int64 = 8192
const AES: int64 = 99  # as a method

const LARGE_EXTRA: int64 = 1
const TIME_EXTRA: int64 = 21589
const AES_EXTRA: int64 = 39169

# The kinds in the upper bits of a mode
export const FILE_MODE: int64 = 32768
export const FOLDER_MODE: int64 = 16384
export const LINK_MODE: int64 = 40960

const OLD_LETTERS = 'ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥₧ƒáíóúñÑªº¿⌐¬½¼¡«»░▒▓│┤╡╢╖╕╣║╗╝╜╛┐└┴┬├─┼╞╟╚╔╩╦╠═╬╧╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀αßΓπΣσµτΦΘΩδ∞φε∩≡±≥≤⌠⌡÷≈°∙·√ⁿ²■ '

# Where the list of the entries is. `shift` is the size of what comes before the archive, such as a program that
# unpacks it.
record Directory:
    start: int64
    size: int64
    count: int64
    exact: bool  # false when only the lowest 16 bits of the count are known
    shift: int64

# None when the end of the file is not the one of a ZIP
fn directory_of(source: Source) -> Result[Option[Directory], ArchiveError]:
    let size = smaller(source.length, END_SIZE + MANY)
    let start = source.length - size
    let data = try source.read_at(start, size)
    let at = end_in(data)
    if at < 0:
        return Ok(None)
    let count = number(data, at + 10, 2)
    let length = number(data, at + 12, 4)
    let offset = number(data, at + 16, 4)
    let end = start + at
    let exact = false
    if number(data, at + 4, 2) != number(data, at + 6, 2):
        return Err(failed(ArchiveReason.Other, `'{source.path}' is a part of an archive in several files`))
    let place = end >= LARGE_PLACE_SIZE ? try source.read_at(end - LARGE_PLACE_SIZE, LARGE_PLACE_SIZE) : []
    if place.len() > 0 and number(place, 0, 4) == LARGE_PLACE_MARK:
        end := try large_end(source, number(place, 8, 8), end - LARGE_PLACE_SIZE - LARGE_END_SIZE)
        let large = try source.read_at(end, LARGE_END_SIZE)
        count := number(large, 32, 8)
        length := number(large, 40, 8)
        offset := number(large, 48, 8)
        exact := true
    if length < 0 or offset < 0 or count < 0 or length > end or offset > end - length:
        return Err(damaged(`'{source.path}': the list of the entries is damaged`))
    return Ok(Directory {
        start: end - length, size: length, count: count, exact: exact, shift: end - length - offset
    })

fn large_end(source: Source, stated: int64, before: int64) -> Result[int64, ArchiveError]:
    for at in [stated, before]:
        if 0 <= at and at <= source.length - LARGE_END_SIZE:
            if number(try source.read_at(at, 4), 0, 4) == LARGE_END_MARK:
                return Ok(at)
    return Err(damaged(`'{source.path}': the list of the entries is damaged`))

# The last place whose comment goes to the end of the file, or the last one at all
fn end_in(data: list[byte]) -> int64:
    let found: int64 = -1
    let at = data.len() - END_SIZE
    loop at >= 0:
        if number(data, at, 4) == END_MARK:
            let end = at + END_SIZE + number(data, at + 20, 2)
            if end == data.len():
                return at
            if found < 0 and end < data.len():
                found := at
        at -= 1
    return found

# None when the file is no ZIP
export fn read_zip(source: Source) -> Result[Option[list[Found]], ArchiveError]:
    let directory = try directory_of(source)
    if directory is Directory:
        if directory.count > MOST_ENTRIES:
            return Err(failed(ArchiveReason.TooLarge, `'{source.path}' has more than {MOST_ENTRIES} entries`))
        source.end := directory.start
        let data = try source.read_at(directory.start, directory.size)
        let found: list[Found] = []
        let at: int64 = 0
        loop at < data.len():
            if data.len() - at < ENTRY_SIZE or number(data, at, 4) != ENTRY_MARK:
                return Err(damaged(`'{source.path}': the list of the entries is damaged`))
            let size = ENTRY_SIZE + number(data, at + 28, 2) + number(data, at + 30, 2) + number(data, at + 32, 2)
            if size > data.len() - at:
                return Err(damaged(`'{source.path}': the list of the entries is damaged`))
            if found.len() == MOST_ENTRIES:
                return Err(failed(ArchiveReason.TooLarge, `'{source.path}' has more than {MOST_ENTRIES} entries`))
            found.append(try entry_at(data, at, directory, source.path))
            at += size
        let same = directory.exact ? directory.count == found.len() : directory.count == (found.len() & MANY)
        if not same:
            return Err(damaged(`'{source.path}': the list of the entries is damaged`))
        return Ok(found)
    return Ok(None)

# What the extra data of an entry says
record Extra:
    size: int64
    stored: int64
    offset: int64
    modified_ms: Option[int64]
    method: int64
    strength: int64
    tag_only: bool  # AES without a checksum of the content

fn entry_at(data: list[byte], at: int64, directory: Directory, archive: string) -> Result[Found, ArchiveError]:
    let flags = number(data, at + 8, 2)
    let clock = number(data, at + 12, 2)
    let crc = number(data, at + 16, 4)
    let name_size = number(data, at + 28, 2)
    let name = name_of(part_of(data, at + ENTRY_SIZE, name_size), flags)
    let extra = extra_of(data, at + ENTRY_SIZE + name_size, number(data, at + 30, 2), Extra {
        size: number(data, at + 24, 4), stored: number(data, at + 20, 4), offset: number(data, at + 42, 4),
        modified_ms: None, method: number(data, at + 10, 2), strength: 0, tag_only: false
    })
    let host = number(data, at + 5, 1)
    let unix = host == 3 or host == 19
    if (host == 0 or host == 11) and name.contains('\\'):
        name := name.replace('\\', '/')
    let mode = unix ? number(data, at + 40, 2) : 0
    if extra.size < 0 or extra.stored < 0 or extra.offset < 0 or extra.offset > directory.start - directory.shift:
        return Err(damaged(`'{archive}/{name}': the sizes are wrong`))
    let hidden = (flags & HIDDEN) != 0
    let form = match extra.method:
        0 => PLAIN
        8 => DEFLATE
        _ => NOT_SUPPORTED
    if (flags & (STRONG | HIDDEN_NAMES)) != 0 or extra.strength < 0 or extra.strength > 3:
        form := NOT_SUPPORTED
    let lock = not hidden ? NO_LOCK : extra.strength > 0 ? int32(extra.strength) : OLD_LOCK
    return Ok(Found {
        path: tidy(name),
        kind: name.ends_with('/') ? EntryKind.Folder : kind_of(mode),
        size: extra.size,
        modified_ms: extra.modified_ms ?? old_time(number(data, at + 14, 2), clock),
        mode: mode == 0 ? -1 : int32(mode & 4095),
        start: extra.offset + directory.shift,
        stored: extra.stored,
        form: form,
        crc: extra.tag_only ? CHECK_END : crc,
        lock: lock,
        check: byte((flags & CRC_AFTER) != 0 ? clock >> 8 : crc >> 24)
    })

fn kind_of(mode: int64) -> EntryKind:
    let kind = mode & 61440
    if kind == LINK_MODE:
        return EntryKind.Link
    if kind == FOLDER_MODE:
        return EntryKind.Folder
    return kind == FILE_MODE or kind == 0 ? EntryKind.File : EntryKind.Other

fn name_of(data: list[byte], flags: int64) -> string:
    # Many programs write UTF-8 and do not say it.
    return match encoding.from_utf8(data):
        Ok(name) => name
        Err(_) => (flags & UTF8) != 0 ? encoding.from_utf8_lossy(data) : old_name(data)

# The letters of the first computers with DOS
fn old_name(data: list[byte]) -> string:
    let letters: list[string] = []
    for letter in OLD_LETTERS:
        letters.append(string(letter))
    let found = ''
    for code in data:
        let value = int64(code)
        let letter = value < 128 ? encoding.from_utf8_lossy([code]) : letters.get(value - 128)
        found := `{found}{letter}`
    return found

fn extra_of(data: list[byte], start: int64, size: int64, known: Extra) -> Extra:
    let found = known
    let at = start
    loop at + 4 <= start + size:
        let length = number(data, at + 2, 2)
        let next = at + 4 + length
        if next > start + size:
            break
        let kind = number(data, at, 2)
        at += 4
        if kind == LARGE_EXTRA:
            let place = at
            let sizes = [found.size, found.stored, found.offset]
            for index in 0..3:
                if sizes.get(index) == LARGE and place + 8 <= next:
                    sizes.set(index, number(data, place, 8))
                    place += 8
            found := Extra { ...found, size: sizes.get(0), stored: sizes.get(1), offset: sizes.get(2) }
        if kind == TIME_EXTRA and length >= 5 and number(data, at, 1) % 2 == 1:
            let seconds = number(data, at + 1, 4)
            found := Extra { ...found, modified_ms: 1000 * (seconds >= 2147483648 ? seconds - 4294967296 : seconds) }
        if kind == AES_EXTRA and length >= 7 and found.method == AES:
            found := Extra {
                ...found, method: number(data, at + 5, 2), strength: number(data, at + 4, 1),
                tag_only: number(data, at, 2) == 2
            }
        at := next
    return found

# The clock of DOS has no zone. It counts as UTC, so that a program gives the same answer everywhere.
fn old_time(date: int64, clock: int64) -> int64:
    let month = (date >> 5) & 15
    let day = date & 31
    let days = days_to(1980 + (date >> 9), month == 0 ? 1 : month, day == 0 ? 1 : day)
    return 1000 * (days * DAY + clock_seconds(clock >> 11, (clock >> 5) & 63, 2 * (clock & 31)))

# The entry with the start of its content in place of the one of its header
export fn located(source: Source, found: Found) -> Result[Found, ArchiveError]:
    let header = try source.read_at(found.start, LOCAL_SIZE)
    if number(header, 0, 4) != LOCAL_MARK:
        return Err(damaged(`'{source.path}/{found.path}': the header is damaged`))
    let size = number(header, 26, 2)
    let start = found.start + LOCAL_SIZE + size + number(header, 28, 2)
    let name = name_of(try source.read_at(found.start + LOCAL_SIZE, size), number(header, 6, 2))
    # With two names, each program could unpack another file.
    if tidy(name) != found.path and tidy(name.replace('\\', '/')) != found.path:
        return Err(damaged(`'{source.path}/{found.path}': the header has another name`))
    if start > source.end or found.stored > source.end - start:
        return Err(damaged(`'{source.path}/{found.path}': the sizes are wrong`))
    return Ok(Found { ...found, start: start })

# Writing

# An entry that is written. `large` keeps room for sizes of 4 GB and more, before they are known.
export record NewEntry:
    name: string  # with a '/' at the end for a folder
    mode: int64  # with its kind
    modified_ms: int64
    start: int64
    size: int64 = 0
    stored: int64 = 0
    crc: int64 = 0
    packs: bool = false
    locks: bool = false
    large: bool = false

fn put_common(out: list[byte], entry: NewEntry, extra_size: int64) -> None:
    let method: int64 = entry.packs ? 8 : 0
    let seconds = entry.modified_ms // 1000
    let day = civil(seconds // DAY)
    let clock = seconds % DAY
    let known = 1980 <= day.year <= 2107
    put(out, entry.large ? 45 : entry.locks ? 51 : 20, 2)
    put(out, UTF8 | (entry.locks ? HIDDEN : 0), 2)
    put(out, entry.locks ? AES : method, 2)
    put(out, known ? (clock // 3600 << 11) | (clock // 60 % 60 << 5) | (clock % 60 // 2) : 0, 2)
    put(out, known ? (day.year - 1980 << 9) | (day.month << 5) | day.day : 33, 2)
    put(out, entry.locks ? 0 : entry.crc, 4)
    put(out, entry.large ? LARGE : entry.stored, 4)
    put(out, entry.large ? LARGE : entry.size, 4)
    put(out, encoding.utf8(entry.name).len(), 2)
    put(out, extra_size, 2)

fn extra_data(entry: NewEntry, large_start: bool) -> list[byte]:
    let extra: list[byte] = []
    if entry.large or large_start:
        put(extra, LARGE_EXTRA, 2)
        put(extra, (entry.large ? 16 : 0) + (large_start ? 8 : 0), 2)
        if entry.large:
            put(extra, entry.size, 8)
            put(extra, entry.stored, 8)
        if large_start:
            put(extra, entry.start, 8)
    let seconds = entry.modified_ms // 1000
    if -2147483648 <= seconds and seconds <= 2147483647:
        put(extra, TIME_EXTRA, 2)
        put(extra, 5, 2)
        put(extra, 1, 1)
        put(extra, seconds, 4)
    if entry.locks:
        put(extra, AES_EXTRA, 2)
        put(extra, 7, 2)
        put(extra, 2, 2)
        put_all(extra, encoding.utf8('AE'))
        put(extra, 3, 1)
        put(extra, entry.packs ? 8 : 0, 2)
    return extra

export fn local_header(entry: NewEntry) -> list[byte]:
    let out: list[byte] = []
    let extra = extra_data(entry, false)
    put(out, LOCAL_MARK, 4)
    put_common(out, entry, extra.len())
    put_all(out, encoding.utf8(entry.name))
    put_all(out, extra)
    return out

export fn put_entry(out: list[byte], entry: NewEntry) -> None:
    let extra = extra_data(entry, entry.start >= LARGE)
    put(out, ENTRY_MARK, 4)
    put(out, 45, 1)
    put(out, 3, 1)  # Unix, which has modes
    put_common(out, entry, extra.len())
    put(out, 0, 6)  # no comment, on the first disk, and no text
    put(out, (entry.mode << 16) | (entry.name.ends_with('/') ? int64(16) : 0), 4)
    put(out, smaller(entry.start, LARGE), 4)
    put_all(out, encoding.utf8(entry.name))
    put_all(out, extra)

export fn end_of_zip(start: int64, size: int64, count: int64) -> list[byte]:
    let out: list[byte] = []
    if start >= LARGE or size >= LARGE or count >= MANY:
        put(out, LARGE_END_MARK, 4)
        put(out, LARGE_END_SIZE - 12, 8)
        put(out, 45, 2)
        put(out, 45, 2)
        put(out, 0, 8)
        put(out, count, 8)
        put(out, count, 8)
        put(out, size, 8)
        put(out, start, 8)
        put(out, LARGE_PLACE_MARK, 4)
        put(out, 0, 4)
        put(out, start + size, 8)
        put(out, 1, 4)
    put(out, END_MARK, 4)
    put(out, 0, 4)
    put(out, smaller(count, MANY), 2)
    put(out, smaller(count, MANY), 2)
    put(out, smaller(size, LARGE), 4)
    put(out, smaller(start, LARGE), 4)
    put(out, 0, 2)
    return out
