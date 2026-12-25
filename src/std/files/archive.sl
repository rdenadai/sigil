module std.files.archive

import std.formats.encoding as encoding
import std.files.fs as fs
import std.files.path as paths
import std.numbers.random as random
import std.chrono.time as time
from std.files.archive.shared import ArchiveError, ArchiveReason, EntryKind, Found, GZIP, NO_LOCK, NOT_SUPPORTED
from std.files.archive.shared import PIECE, Source, damaged, failed, has_cryptography, joined, on_disk
from std.files.archive.shared import packed, smaller, source_of, stays_inside, target_of, tidy
from std.files.archive.tar import header_of, NewTarEntry, padding, read_tar, skip_bytes, zeros
from std.files.archive.zip import end_of_zip, FILE_MODE, FOLDER_MODE, LINK_MODE, local_header, located, NewEntry
from std.files.archive.zip import put_entry
from std.files.archive.zip import read_zip
from std.files.io import File

export ArchiveReason
export ArchiveError
export EntryKind

const LONGEST_TARGET: int64 = 4096

export class Entry:
    pub path: string
    pub size: int64
    pub modified: time.Timestamp
    pub kind: EntryKind

    fn new(path: string, size: int64, modified: time.Timestamp, kind: EntryKind):
        self.path = path
        self.size = size
        self.modified = modified
        self.kind = kind

# Looks at the content of the file to know the format.
export fn open(path: string, password: string = '') -> Result[Archive, ArchiveError]:
    let source = try source_of(path)
    let start = try source.read_at(0, smaller(source.length, 2))
    let zipped = start == [byte(31), byte(139)]
    let marked = start == [byte(80), byte(75)]
    # The last bytes of a TAR can be those of a ZIP inside, so they come last.
    if marked:
        let entries = try read_zip(source)
        if entries is list[Found]:
            return Ok(Archive(source, entries, password, true))
    let entries = try read_tar(source, zipped)
    if entries is list[Found]:
        if password != '':
            return Err(failed(ArchiveReason.WrongPassword, `'{path}': a TAR archive cannot have a password`))
        return Ok(Archive(source, entries, password, false))
    if not marked and not zipped:
        let others = try read_zip(source)
        if others is list[Found]:
            return Ok(Archive(source, others, password, true))
    return Err(failed(ArchiveReason.NotAnArchive, `'{path}' is not a ZIP or a TAR archive`))

export class Archive:
    source: Source
    found: list[Found]
    password: string
    is_zip: bool
    places: map[string, int64] = {}

    fn new(source: Source, found: list[Found], password: string, is_zip: bool):
        self.source = source
        self.found = found
        self.password = password
        self.is_zip = is_zip
        for index, entry in found:
            self.places.set(entry.path, int64(index))

    pub fn entries(self) -> list[Entry]:
        let entries: list[Entry] = []
        for entry in self.found:
            let modified = time.at(time.milliseconds(float64(entry.modified_ms)))
            # Only a ZIP counts the target of a link as its size.
            entries.append(Entry(entry.path, entry.kind == EntryKind.Link ? 0 : entry.size, modified, entry.kind))
        return entries

    # The content of one entry in memory. A larger one is an error.
    pub fn read_bytes(self, path: string, limit: int64 = 100000000) -> Result[list[byte], ArchiveError]:
        requires limit >= 0
        let entry = try self.file_at(path)
        if entry.size > limit:
            return Err(failed(ArchiveReason.TooLarge, `'{entry.path}' has more than {limit} bytes`))
        return on_disk((try self.content(entry)).read_bytes())

    pub fn read_text(self, path: string, limit: int64 = 100000000) -> Result[string, ArchiveError]:
        requires limit >= 0
        return match encoding.from_utf8(try self.read_bytes(path, limit)):
            Ok(text) => Ok(text)
            Err(error) => Err(failed(ArchiveReason.Other, `'{path}': {error.message}`))

    # For an entry that does not fit in memory
    pub fn open_file(self, path: string) -> Result[File, ArchiveError]:
        return self.content(try self.file_at(path))

    # Checks every path, and what is on the disk, before it writes the first file.
    pub fn extract_to(
        self, folder: string, limit: int64 = 10000000000, max_entries: int64 = 100000, overwrite: bool = false
    ) -> Result[None, ArchiveError]:
        requires limit >= 0 and max_entries >= 0
        if self.found.len() > max_entries:
            return Err(failed(ArchiveReason.TooLarge, `'{self.source.path}' has more than {max_entries} entries`))
        let left = limit
        for entry in self.found:
            # The content cannot be longer than the size, which reading it checks.
            if entry.size > left:
                return Err(failed(ArchiveReason.TooLarge, `'{self.source.path}' has more than {limit} bytes`))
            left -= entry.size
        let links = try self.checked()
        let place = folder == '' ? '.' : folder
        try on_disk(fs.make_dir(place, parents=true))
        let disk = Disk(place, overwrite)
        for entry in self.found:
            try disk.check(entry)
        try self.write_files(disk)
        # A link comes after all the files, so nothing can be written through it.
        for link in links:
            try disk.link(link.path, link.target)
        return disk.finish()

    fn file_at(self, path: string) -> Result[Found, ArchiveError]:
        let place = self.places.get(tidy(path), -1)
        if place >= 0:
            let entry = self.found.get(place)
            if entry.kind != EntryKind.File:
                return Err(failed(ArchiveReason.Other, `'{path}' is not a file`))
            return Ok(entry)
        return Err(failed(ArchiveReason.NotFound, `'{self.source.path}' has no entry '{path}'`))

    fn content(self, entry: Found) -> Result[File, ArchiveError]:
        let place = self.is_zip ? try located(self.source, entry) : entry
        return self.source.content(place, self.password)

    # Refuses an archive with a path that leaves the folder. Returns the links with their targets.
    fn checked(self) -> Result[list[Found], ArchiveError]:
        let kinds: map[string, EntryKind] = {}
        let links: list[Found] = []
        for entry in self.found:
            if not stays_inside(entry.path):
                return Err(unsafe_entry(entry.path, 'leaves the folder'))
            if entry.path == '.' and entry.kind != EntryKind.Folder:
                return Err(unsafe_entry(entry.path, 'is the folder itself'))
            if entry.kind == EntryKind.Other:
                return Err(unsafe_entry(entry.path, 'is not a file, a folder, or a link'))
            if entry.path in kinds:
                if entry.kind != EntryKind.Folder or kinds.get(entry.path, entry.kind) != EntryKind.Folder:
                    return Err(unsafe_entry(entry.path, 'is there twice'))
            kinds.set(entry.path, entry.kind)
            if entry.kind == EntryKind.Link:
                links.append(Found { ...entry, target: try self.link_target(entry) })
            else if entry.kind == EntryKind.File and (entry.lock != NO_LOCK or entry.form == NOT_SUPPORTED):
                # This also finds a wrong password.
                try self.content(entry)
        for entry in self.found:
            let above: list[string] = []
            for part in entry.path.split('/'):
                if above.len() > 0 and kinds.get(joined(above), EntryKind.Folder) != EntryKind.Folder:
                    return Err(unsafe_entry(entry.path, 'goes through a link or a file'))
                above.append(part)
        for link in links:
            if not lands_inside(link, kinds):
                return Err(unsafe_entry(link.path, 'is a link that leaves the folder'))
        return Ok(links)

    fn link_target(self, entry: Found) -> Result[string, ArchiveError]:
        if not self.is_zip:
            return Ok(entry.target)
        if entry.size > LONGEST_TARGET:
            return Err(unsafe_entry(entry.path, 'is a link that is too long'))
        let text = encoding.from_utf8(try on_disk((try self.content(entry)).read_bytes()))
        return match text:
            Ok(target) => Ok(target)
            Err(_) => Err(unsafe_entry(entry.path, 'is a link to a name that is not UTF-8'))

    fn write_files(self, disk: Disk) -> Result[None, ArchiveError]:
        let zipped: Option[File] = None  # a .tar.gz, from its start to its end
        let at: int64 = 0
        for entry in self.found:
            if entry.kind == EntryKind.Folder:
                try disk.folder(entry)
            else if entry.kind == EntryKind.File:
                if entry.form != GZIP:
                    try disk.write(entry, try self.content(entry))
                else:
                    if entry.skip < at:
                        zipped := None  # The other name of a file that came before
                        at := 0
                    let file = zipped ?? try self.source.unzipped()
                    zipped := file
                    try skip_bytes(file, entry.skip - at, self.source.path)
                    try disk.write(entry, file)
                    at := entry.skip + entry.size
        return Ok(None)

fn unsafe_entry(path: string, problem: string) -> ArchiveError:
    return failed(ArchiveReason.Unsafe, `'{path}' {problem}`)

# Whether a link goes to a place in the folder, and does not go through another link: `a/..` is not here after `a`.
fn lands_inside(link: Found, kinds: map[string, EntryKind]) -> bool:
    if link.target == '' or link.target.starts_with('/'):
        return false
    let above = link.path.split('/')
    above.pop()
    for part in link.target.split('/'):
        if kinds.get(joined(above), EntryKind.Folder) == EntryKind.Link:
            return false
        if part == '..':
            if above.len() == 0:
                return false
            above.pop()
        else if part != '' and part != '.':
            above.append(part)
    return true

# The folder where the entries go.
class Disk:
    root: string
    overwrite: bool
    folders: set[string] = {}  # the ones that are there
    modes: list[Found] = []

    fn new(root: string, overwrite: bool):
        self.root = root
        self.overwrite = overwrite

    fn place(self, path: string) -> string:
        return path == '.' ? self.root : paths.join(self.root, path)

    # Fails when the entry cannot go there. A link on the disk could lead out of the folder.
    pub fn check(self, entry: Found) -> Result[None, ArchiveError]:
        if entry.path == '.':
            return Ok(None)
        let above: list[string] = []
        for part in entry.path.split('/'):
            if above.len() > 0:
                try self.check_folder(joined(above))
            above.append(part)
        if entry.kind == EntryKind.Folder:
            return self.check_folder(entry.path)
        let kind = try kind_on_disk(self.place(entry.path))
        if kind == '' or self.overwrite and kind != 'directory':
            return Ok(None)
        return Err(failed(ArchiveReason.AlreadyExists, `'{self.place(entry.path)}' exists already`))

    fn check_folder(self, path: string) -> Result[None, ArchiveError]:
        if path in self.folders:
            return Ok(None)
        let kind = try kind_on_disk(self.place(path))
        if kind == 'link':
            return Err(unsafe_entry(self.place(path), 'is a link on the disk, which can leave the folder'))
        if kind != '' and kind != 'directory':
            return Err(failed(ArchiveReason.AlreadyExists, `'{self.place(path)}' exists already`))
        if kind == 'directory':
            self.folders.add(path)
        return Ok(None)

    pub fn folder(self, entry: Found) -> Result[None, ArchiveError]:
        if entry.path != '.':
            try self.make_folder(entry.path)
            self.modes.append(entry)
        return Ok(None)

    fn make_folder(self, path: string) -> Result[None, ArchiveError]:
        if path not in self.folders:
            try on_disk(fs.make_dir(self.place(path), parents=true))
            self.folders.add(path)
        return Ok(None)

    # Makes room for an entry. Nothing is there when it is written, so it cannot go through a link.
    fn clear(self, path: string) -> Result[None, ArchiveError]:
        let above = path.split('/')
        above.pop()
        if above.len() > 0:
            try self.make_folder(joined(above))
        if self.overwrite and (try kind_on_disk(self.place(path))) != '':
            try on_disk(fs.remove(self.place(path)))
        return Ok(None)

    pub fn write(self, entry: Found, content: File) -> Result[None, ArchiveError]:
        try self.clear(entry.path)
        let place = self.place(entry.path)
        let file = try on_disk(fs.create_new(place))
        let left = entry.size
        # A read of nothing also finds what is wrong with an empty entry.
        if left == 0 and entry.form != GZIP:
            try on_disk(content.read(1))
        loop left > 0:
            let piece = try on_disk(content.read(int32(smaller(PIECE, left))))
            if piece is list[byte]:
                try on_disk(file.write_bytes(piece))
                left -= piece.len()
            else:
                return Err(damaged(`'{entry.path}': the end of the data is missing`))
        try on_disk(file.close())
        if entry.mode >= 0:
            try on_disk(fs.set_mode(place, entry.mode & 511))
        return Ok(None)

    pub fn link(self, path: string, target: string) -> Result[None, ArchiveError]:
        try self.clear(path)
        return on_disk(fs.make_link(target, self.place(path)))

    # The modes of the folders come last, because one can forbid to write into the folder.
    pub fn finish(self) -> Result[None, ArchiveError]:
        loop true:
            let entry = self.modes.pop()
            if entry is Found:
                if entry.mode >= 0:
                    try on_disk(fs.set_mode(self.place(entry.path), entry.mode & 511))
            else:
                break
        return Ok(None)

# What the path itself is, or '' when nothing has that name
fn kind_on_disk(path: string) -> Result[string, ArchiveError]:
    return match on_disk(fs.info(path, follow=false)):
        Ok(info) => Ok(info.kind)
        Err(error) => error.reason == ArchiveReason.NotFound ? Ok('') : Err(error)

# Writing

# Looks at the name of the file to know the format. `level` goes from 0, only stored, to 9, the smallest.
export fn create(path: string, password: string = '', level: int32 = 6) -> Result[ArchiveWriter, ArchiveError]:
    requires 0 <= level <= 9
    let is_zip = path.ends_with('.zip')
    let zipped = path.ends_with('.tar.gz') or path.ends_with('.tgz')
    if not is_zip and not zipped and not path.ends_with('.tar'):
        return Err(failed(ArchiveReason.NotAnArchive, `'{path}' does not end with .zip, .tar, .tar.gz, or .tgz`))
    if password != '' and not is_zip:
        return Err(failed(ArchiveReason.WrongPassword, `'{path}': a TAR archive cannot have a password`))
    if password != '' and not has_cryptography():
        return Err(failed(ArchiveReason.Other, 'a password needs OpenSSL 3: install libssl3'))
    let own_path = paths.normalize(try on_disk(paths.absolute(path)))
    return Ok(ArchiveWriter(try target_of(path, zipped ? level : -1), own_path, is_zip, password, level))

export class ArchiveWriter:
    file: File
    own_path: string
    is_zip: bool
    password: string
    level: int32
    names: set[string] = {}
    at: int64 = 0
    directory: list[byte] = []  # of a ZIP
    failure: Option[ArchiveError] = None  # it stays, because the file has a part of an entry
    closed: bool = false

    fn new(file: File, own_path: string, is_zip: bool, password: string, level: int32):
        self.file = file
        self.own_path = own_path
        self.is_zip = is_zip
        self.password = password
        self.level = level

    # A file, or a folder with all that is in it. `name` is its place in the archive.
    pub fn add(self, path: string, name: string = '') -> Result[None, ArchiveError]:
        try self.ready()
        let place = name == '' ? inside_name(path) : tidy(name)
        if not stays_inside(place):
            return Err(unsafe_entry(place, 'leaves the archive'))
        let info = try on_disk(fs.info(path))
        if info.kind != 'directory':
            return self.add_path(path, place, info)
        if place != '.':
            try self.add_path(path, place, info)
        for entry in try on_disk(fs.walk(path)):
            # The archive can be in the folder that goes into it.
            if paths.normalize(try on_disk(paths.absolute(entry))) != self.own_path:
                let below = paths.relative(entry, path) ?? entry
                try self.add_path(entry, tidy(`{place}/{below}`), try on_disk(fs.info(entry, follow=false)))
        return Ok(None)

    pub fn add_text(self, name: string, text: string) -> Result[None, ArchiveError]:
        return self.add_bytes(name, encoding.utf8(text))

    pub fn add_bytes(self, name: string, data: list[byte]) -> Result[None, ArchiveError]:
        try self.ready()
        let now = time.now().since_epoch().nanoseconds() // 1000000
        try self.take_name(tidy(name))
        return self.kept(self.write_entry(tidy(name), EntryKind.File, 420, now, data.len(), data, None))

    # Finishes the archive. Without it, the file is not complete.
    @finishes
    pub fn close(self) -> Result[None, ArchiveError]:
        try self.ready()
        self.closed := true
        if self.is_zip:
            try on_disk(self.file.write_bytes(self.directory))
            try on_disk(self.file.write_bytes(end_of_zip(self.at, self.directory.len(), self.names.len())))
        else:
            try on_disk(self.file.write_bytes(zeros(1024)))
        return on_disk(self.file.close())

    fn ready(self) -> Result[None, ArchiveError]:
        let failure = self.failure
        if failure is ArchiveError:
            return Err(failure)
        if self.closed:
            return Err(failed(ArchiveReason.Other, `'{self.own_path}': the archive is closed`))
        return Ok(None)

    fn kept(self, result: Result[None, ArchiveError]) -> Result[None, ArchiveError]:
        match result:
            Ok(_) => None
            Err(error) => self.keep(error)
        return result

    fn keep(self, error: ArchiveError) -> None:
        self.failure := error

    fn take_name(self, place: string) -> Result[None, ArchiveError]:
        if not stays_inside(place) or place == '.':
            return Err(unsafe_entry(place, 'is no name for an entry'))
        if not self.names.add(place):
            return Err(failed(ArchiveReason.AlreadyExists, `the archive has an entry '{place}' already`))
        return Ok(None)

    fn add_path(self, path: string, place: string, info: fs.FileInfo) -> Result[None, ArchiveError]:
        let mode = int64(info.mode & 4095)
        if info.kind == 'directory':
            try self.take_name(place)
            return self.kept(self.write_entry(place, EntryKind.Folder, mode, info.modified_ms, 0, [], None))
        if info.kind == 'link':
            let target = encoding.utf8(try on_disk(fs.read_link(path)))
            try self.take_name(place)
            return self.kept(self.write_entry(place, EntryKind.Link, 511, info.modified_ms, target.len(), target, None))
        if info.kind != 'file':
            return Err(failed(ArchiveReason.Other, `'{path}' is not a file, a folder, or a link`))
        let file = try on_disk(fs.open(path))
        try self.take_name(place)
        return self.kept(self.write_entry(place, EntryKind.File, mode, info.modified_ms, info.size, [], file))

    # The content is `data`, or `size` bytes of the file.
    fn write_entry(
        self, place: string, kind: EntryKind, mode: int64, modified_ms: int64, size: int64, data: list[byte],
        file: Option[File]
    ) -> Result[None, ArchiveError]:
        let name = kind == EntryKind.Folder ? `{place}/` : place
        if self.is_zip:
            return self.write_zip_entry(name, kind, mode, modified_ms, size, data, file)
        let target = kind == EntryKind.Link ? encoding.from_utf8_lossy(data) : ''
        let entry = NewTarEntry {
            path: name, kind: kind, mode: mode, modified_ms: modified_ms, target: target,
            size: kind == EntryKind.Link ? 0 : size
        }
        try on_disk(self.file.write_bytes(header_of(entry)))
        if kind == EntryKind.Link:
            return Ok(None)
        if file is File:
            let left = size
            loop left > 0:
                let piece = try self.piece_of(file, left, place)
                try on_disk(self.file.write_bytes(piece))
                left -= piece.len()
        else:
            try on_disk(self.file.write_bytes(data))
        return on_disk(self.file.write_bytes(padding(size)))

    fn write_zip_entry(
        self, name: string, kind: EntryKind, mode: int64, modified_ms: int64, size: int64, data: list[byte],
        file: Option[File]
    ) -> Result[None, ArchiveError]:
        if encoding.utf8(name).len() > 65535:
            return Err(failed(ArchiveReason.Other, `'{name}' is too long for a ZIP`))
        let locks = self.password != '' and kind != EntryKind.Folder
        let packs = self.level > 0 and kind == EntryKind.File and size > 0
        let bits = match kind:
            EntryKind.Folder => FOLDER_MODE
            EntryKind.Link => LINK_MODE
            _ => FILE_MODE
        let entry = NewEntry {
            name: name, mode: bits | mode, modified_ms: modified_ms, start: self.at, packs: packs, locks: locks,
            large: size >= 4000000000
        }
        let header = local_header(entry)
        try on_disk(self.file.write_bytes(header))
        let salt = locks ? try salted(random.secure_bytes(16)) : []
        let content = packed(packs ? self.level : 0, self.password, salt)
        let stored: int64 = 0
        if file is File:
            let left = size
            loop left > 0:
                let piece = try self.piece_of(file, left, name)
                left -= piece.len()
                stored += try self.write_packed(content.add(piece, false))
        else:
            stored += try self.write_packed(content.add(data, false))
        if kind != EntryKind.Folder:
            stored += try self.write_packed(content.add([], true))
        let whole = NewEntry { ...entry, size: size, stored: stored, crc: content.crc() }
        # The header has the sizes, which nobody knew before.
        try on_disk(self.file.seek(self.at))
        try on_disk(self.file.write_bytes(local_header(whole)))
        self.at += header.len() + stored
        try on_disk(self.file.seek(self.at))
        put_entry(self.directory, whole)
        return Ok(None)

    fn write_packed(self, data: list[byte]) -> Result[int64, ArchiveError]:
        try on_disk(self.file.write_bytes(data))
        return Ok(data.len())

    fn piece_of(self, file: File, left: int64, name: string) -> Result[list[byte], ArchiveError]:
        let piece = try on_disk(file.read(int32(smaller(PIECE, left))))
        if piece is list[byte]:
            return Ok(piece)
        return Err(failed(ArchiveReason.Other, `'{name}' became shorter while it was read`))

fn salted(result: Result[list[byte], random.RandomError]) -> Result[list[byte], ArchiveError]:
    return match result:
        Ok(salt) => Ok(salt)
        Err(error) => Err(failed(ArchiveReason.Other, error.message))

# The place of a path of the disk in the archive: without the start that leads to the root or out of this folder
fn inside_name(path: string) -> string:
    let kept: list[string] = []
    for part in paths.parts(paths.normalize(path)):
        if part != '/' and part != '..':
            kept.append(part)
    return tidy(joined(kept))
