module std.files.io

export enum IoReason:
    NotFound
    PermissionDenied
    AlreadyExists
    IsDirectory
    NotDirectory
    NotEmpty
    NoSpace
    InvalidData
    InvalidArgument
    Closed
    Other { errno: int32 }

export record IoError:
    reason: IoReason
    message: string

export protocol Reader:
    fn read(self, count: int32) -> Result[Option[list[byte]], IoError] & {Blocking}:
        ...
    fn read_line(self) -> Result[Option[string], IoError] & {Blocking}:
        ...
    fn read_text(self) -> Result[string, IoError] & {Blocking}:
        ...

export protocol Writer:
    fn write(self, text: string) -> Result[None, IoError] & {Blocking}:
        ...
    fn write_bytes(self, data: list[byte]) -> Result[None, IoError] & {Blocking}:
        ...
    fn flush(self) -> Result[None, IoError] & {Blocking}:
        ...

export class File:
    source: FileHandle

    fn new(source: FileHandle) -> File:
        self.source = source
        return self

    pub fn read(self, count: int32) -> Result[Option[list[byte]], IoError]:
        return file_read(self.source, count)

    pub fn read_line(self) -> Result[Option[string], IoError]:
        return file_read_line(self.source)

    pub fn read_text(self) -> Result[string, IoError]:
        return file_read_text(self.source)

    pub fn read_bytes(self) -> Result[list[byte], IoError]:
        return file_read_bytes(self.source)

    # All of `count` bytes, or an error when there are fewer.
    pub fn read_exact(self, count: int64) -> Result[list[byte], IoError]:
        return file_read_exact(self.source, count)

    pub fn lines(self) -> Iterator[string]:
        return file_lines(self.source)

    pub fn write(self, text: string) -> Result[None, IoError]:
        return file_write(self.source, text)

    pub fn write_line(self, text: string) -> Result[None, IoError]:
        return file_write_line(self.source, text)

    pub fn write_bytes(self, data: list[byte]) -> Result[None, IoError]:
        return file_write_bytes(self.source, data)

    pub fn flush(self) -> Result[None, IoError]:
        return file_flush(self.source)

    pub fn sync(self) -> Result[None, IoError]:
        return file_sync(self.source)

    pub fn position(self) -> Result[int64, IoError]:
        return file_position(self.source)

    pub fn seek(self, position: int64) -> Result[None, IoError]:
        return file_seek(self.source, position)

    pub fn size(self) -> Result[int64, IoError]:
        return file_size(self.source)

    pub fn truncate(self, size: int64) -> Result[None, IoError]:
        return file_truncate(self.source, size)

    @finishes
    pub fn close(self) -> Result[None, IoError]:
        return file_close(self.source)

    # True when the file is an open terminal, such as stdout in an interactive shell.
    pub fn is_terminal(self) -> bool:
        return file_is_terminal(self.source)

export class Buffer:
    source: FileHandle

    fn new(source: FileHandle) -> Buffer:
        self.source = source
        return self

    pub static fn default() -> Buffer:
        return Buffer(buffer_new(''))

    pub fn read(self, count: int32) -> Result[Option[list[byte]], IoError]:
        return buffer_read(self.source, count)

    pub fn read_line(self) -> Result[Option[string], IoError]:
        return buffer_read_line(self.source)

    pub fn read_text(self) -> Result[string, IoError]:
        return buffer_read_text(self.source)

    pub fn read_bytes(self) -> Result[list[byte], IoError]:
        return buffer_read_bytes(self.source)

    # All of `count` bytes, or an error when there are fewer.
    pub fn read_exact(self, count: int64) -> Result[list[byte], IoError]:
        return buffer_read_exact(self.source, count)

    pub fn lines(self) -> Iterator[string]:
        return buffer_lines(self.source)

    pub fn write(self, text: string) -> Result[None, IoError]:
        return buffer_write(self.source, text)

    pub fn write_line(self, text: string) -> Result[None, IoError]:
        return buffer_write_line(self.source, text)

    pub fn write_bytes(self, data: list[byte]) -> Result[None, IoError]:
        return buffer_write_bytes(self.source, data)

    pub fn flush(self) -> Result[None, IoError]:
        return Ok(None)

    pub fn text(self) -> Result[string, IoError]:
        return buffer_text(self.source)

    pub fn bytes(self) -> list[byte]:
        return buffer_content(self.source)

    pub fn size(self) -> int64:
        return buffer_size(self.source)

    pub fn len(self) -> int64:
        return buffer_size(self.source)

    pub fn clear(self) -> None:
        buffer_clear(self.source)

export fn buffer(text: string = '') -> Buffer:
    return Buffer(buffer_new(text))

export fn stdin() -> File:
    return File(standard_file(0))

export fn stdout() -> File:
    return File(standard_file(1))

export fn stderr() -> File:
    return File(standard_file(2))
