module std.data.sqlite

from std.formats.document import variant_named, variant_names
from std.language.refinement import RefinementError
from std.chrono.time import Duration, seconds

export enum OpenMode:
    Create
    Write
    Read

export enum SqliteReason:
    Busy
    Constraint
    NotADatabase
    ReadOnly
    Sql
    Value
    Closed
    Other { code: int32 }

# The message never has a value of the program in it.
export record SqliteError:
    reason: SqliteReason
    message: string

export protocol FromRow:
    static fn from_row(row: Row) -> Result[Self, SqliteError]

# What a request asks and which reason it failed for are the numbers of src/runtime/std/data/sqlite/sqlite.h.
const OPEN: int32 = 0
const CLOSE: int32 = 1
const EXECUTE: int32 = 2
const QUERY: int32 = 3
const ROWS: int32 = 4
const NEXT: int32 = 5
const BEGIN: int32 = 6
const COMMIT: int32 = 7
const ROLLBACK: int32 = 8
const STEPS: int32 = 9

# `OpenMode.Create` makes a file that is not there.
export fn open(
    path: string, mode: OpenMode = OpenMode.Create, timeout: Duration = seconds(5), wal: bool = false
) -> Result[Database, SqliteError]:
    let connection = connection_of(path, mode, timeout, wal)
    try done(request_new(connection, OPEN, ''))
    return Ok(Database(connection))

# As `open`, for async code. One connection does one call after the other.
export async fn connect(
    path: string, mode: OpenMode = OpenMode.Create, timeout: Duration = seconds(5), wal: bool = false
) -> Result[AsyncDatabase, SqliteError]:
    let connection = connection_of(path, mode, timeout, wal)
    try await awaited(request_new(connection, OPEN, ''))
    return Ok(AsyncDatabase(connection))

# What a database and a transaction have in common. `owner` is the request that began the transaction.
class Session:
    connection: Connection
    owner: Option[Request]

    fn new(connection: Connection, owner: Option[Request]):
        self.connection = connection
        self.owner = owner

    # How many rows it changed.
    pub fn execute(self, sql: string, values: Values = []) -> Result[int64, SqliteError]:
        return Ok(changes(try done(self.asked(EXECUTE, sql, values))))

    pub fn query(self, sql: string, values: Values = []) -> Result[list[Row], SqliteError]:
        return rows_in(try done(self.asked(QUERY, sql, values)))

    pub fn query_as[T: FromRow](self, sql: string, values: Values = []) -> Result[list[T], SqliteError]:
        return records[T](try self.query(sql, values))

    # As `query`, but one row at a time.
    pub fn rows(self, sql: string, values: Values = []) -> Result[Iterator[Row], SqliteError]:
        return Ok(each(self.connection, try done(self.asked(ROWS, sql, values))))

    pub fn last_id(self) -> int64:
        return last_id(self.connection)

    fn asked(self, kind: int32, sql: string = '', values: Values = []) -> Request:
        return request_of(self.connection, self.owner, kind, sql, values)

export class Database(Session):
    fn new(connection: Connection):
        super(connection, None)

    # Nothing outside of the transaction can run until it ends.
    pub fn begin(self) -> Result[Transaction, SqliteError]:
        return Ok(Transaction(self.connection, try done(self.asked(BEGIN))))

    # Runs the steps that the database has not had yet.
    pub fn migrate(self, steps: list[string]) -> Result[None, SqliteError]:
        try done(migration(self.connection, steps))
        return Ok(None)

    pub fn close(self) -> Result[None, SqliteError]:
        try done(self.asked(CLOSE))
        return Ok(None)

# One that goes away without a `commit` undoes its changes.
export class Transaction(Session):
    fn new(connection: Connection, began: Request):
        super(connection, began)

    pub fn commit(self) -> Result[None, SqliteError]:
        try done(self.asked(COMMIT))
        return Ok(None)

    pub fn rollback(self) -> Result[None, SqliteError]:
        try done(self.asked(ROLLBACK))
        return Ok(None)

# The same for async code.
class AsyncSession:
    connection: Connection
    owner: Option[Request]

    fn new(connection: Connection, owner: Option[Request]):
        self.connection = connection
        self.owner = owner

    pub async fn execute(self, sql: string, values: Values = []) -> Result[int64, SqliteError]:
        return Ok(changes(try await awaited(self.asked(EXECUTE, sql, values))))

    pub async fn query(self, sql: string, values: Values = []) -> Result[list[Row], SqliteError]:
        return rows_in(try await awaited(self.asked(QUERY, sql, values)))

    pub async fn query_as[T: FromRow](self, sql: string, values: Values = []) -> Result[list[T], SqliteError]:
        return records[T](try await self.query(sql, values))

    pub async fn rows(self, sql: string, values: Values = []) -> Result[AsyncRows, SqliteError]:
        let first = try await awaited(self.asked(ROWS, sql, values))
        return Ok(AsyncRows(self.connection, first, first))

    pub fn last_id(self) -> int64:
        return last_id(self.connection)

    fn asked(self, kind: int32, sql: string = '', values: Values = []) -> Request:
        return request_of(self.connection, self.owner, kind, sql, values)

export class AsyncDatabase(AsyncSession):
    fn new(connection: Connection):
        super(connection, None)

    pub async fn begin(self) -> Result[AsyncTransaction, SqliteError]:
        return Ok(AsyncTransaction(self.connection, try await awaited(self.asked(BEGIN))))

    pub async fn migrate(self, steps: list[string]) -> Result[None, SqliteError]:
        try await awaited(migration(self.connection, steps))
        return Ok(None)

    pub async fn close(self) -> Result[None, SqliteError]:
        try await awaited(self.asked(CLOSE))
        return Ok(None)

export class AsyncTransaction(AsyncSession):
    fn new(connection: Connection, began: Request):
        super(connection, began)

    pub async fn commit(self) -> Result[None, SqliteError]:
        try await awaited(self.asked(COMMIT))
        return Ok(None)

    pub async fn rollback(self) -> Result[None, SqliteError]:
        try await awaited(self.asked(ROLLBACK))
        return Ok(None)

# The rows of a query, read in parts. An Iterator could not wait for the next part.
export class AsyncRows:
    connection: Connection
    first: Request
    part: Request
    at: int64 = 0

    fn new(connection: Connection, first: Request, part: Request):
        self.connection = connection
        self.first = first
        self.part = part

    # None after the last row.
    pub async fn next(self) -> Result[Option[Row], SqliteError]:
        if self.at == row_count(self.part):
            if finished(self.part):
                return Ok(None)
            let part = request_of(self.connection, self.first, NEXT, '', [])
            try await awaited(part)
            self.part := part
            self.at := 0
            if row_count(part) == 0:
                return Ok(None)
        self.at += 1
        return Ok(try row_in(self.part, self.at - 1))

# Requests

fn connection_of(path: string, mode: OpenMode, timeout: Duration, wal: bool) -> Connection:
    let number = match mode:
        OpenMode.Read => 0
        OpenMode.Write => 1
        OpenMode.Create => 2
    return connection_new(path, number, int64(timeout.milliseconds()), wal)

fn request_of(connection: Connection, owner: Option[Request], kind: int32, sql: string, values: Values) -> Request:
    let request = request_new(connection, kind, sql)
    if owner is Request:
        within(request, owner)
    match values:
        items: list[Given] => bind_items(request, items)
        fields: map[string, Given] => bind_fields(request, fields)
    return request

fn migration(connection: Connection, steps: list[string]) -> Request:
    let request = request_new(connection, STEPS, '')
    for step in steps:
        bind_text(request, '', step)
    return request

fn bind_items(request: Request, items: list[Given]) -> None:
    for item in items:
        bind(request, '', item)

fn bind_fields(request: Request, fields: map[string, Given]) -> None:
    for name, value in fields:
        bind(request, `:{name}`, value)

fn bind(request: Request, name: string, value: Given) -> None:
    match value:
        None => bind_null(request, name)
        flag: bool => bind_int(request, name, flag ? 1 : 0)
        number: int64 => bind_int(request, name, number)
        real: float64 => bind_real(request, name, real)
        text: string => bind_text(request, name, text)
        data: list[byte] => bind_bytes(request, name, data)

fn done(request: Request) -> Result[Request, SqliteError]:
    now(request)
    return answered(request)

async fn awaited(request: Request) -> Result[Request, SqliteError]:
    await later(request)
    return answered(request)

fn answered(request: Request) -> Result[Request, SqliteError]:
    let number = reason(request)
    if number < 0:
        return Ok(request)
    let reason = match number:
        0 => SqliteReason.Busy
        1 => SqliteReason.Constraint
        2 => SqliteReason.NotADatabase
        3 => SqliteReason.ReadOnly
        4 => SqliteReason.Sql
        5 => SqliteReason.Value
        6 => SqliteReason.Closed
        _ => SqliteReason.Other { code: code(request) }
    return Err(SqliteError { reason: reason, message: message(request) })

# Rows

fn rows_in(request: Request) -> Result[list[Row], SqliteError]:
    let found: list[Row] = []
    for number in 0..row_count(request):
        found.append(try row_in(request, number))
    return Ok(found)

fn row_in(request: Request, row: int64) -> Result[Row, SqliteError]:
    let found: Row = {}
    for column in 0..column_count(request):
        let name = column_name(request, column)
        found.set(name, try value_in(request, row, column, name))
    return Ok(found)

fn value_in(request: Request, row: int64, column: int64, name: string) -> Result[Value, SqliteError]:
    let kind = kind_at(request, row, column)
    if kind == 1:
        return Ok(int_at(request, row, column))
    if kind == 2:
        return Ok(real_at(request, row, column))
    if kind == 4:
        return Ok(bytes_at(request, row, column))
    if kind == 5:
        return Ok(None)
    let text = text_at(request, row, column)
    if text is None:
        return Err(unfit(name, 'has a text that is not UTF-8'))
    return Ok(text)

fn each(connection: Connection, first: Request) -> Iterator[Row]:
    let part = first
    loop true:
        for number in 0..row_count(part):
            yield try carried(row_in(part, number))
        if finished(part):
            break
        part := request_of(connection, first, NEXT, '', [])
        pull(part)
        try carried(answered(part))

fn carried[T](result: Result[T, SqliteError]) -> Result[T, PipelineError]:
    return match result:
        Ok(value) => Ok(value)
        Err(error) => Err(PipelineError { code: 'sqlite', message: error.message })

# Records. `@derive(FromRow)` writes a function that calls these.

fn records[T: FromRow](rows: list[Row]) -> Result[list[T], SqliteError]:
    let found: list[T] = []
    for row in rows:
        found.append(try T.from_row(row))
    return Ok(found)

fn unfit(column: string, what: string) -> SqliteError:
    return SqliteError { reason: SqliteReason.Value, message: `the column '{column}' {what}` }

fn column(row: Row, name: string) -> Result[Value, SqliteError]:
    return name in row ? Ok(row.get(name)) : Err(unfit(name, 'is missing'))

fn field[T](name: string, found: Result[T, string]) -> Result[T, SqliteError]:
    return match found:
        Ok(value) => Ok(value)
        Err(problem) => Err(unfit(name, problem))

fn checked[T](found: Result[T, RefinementError]) -> Result[T, string]:
    return match found:
        Ok(value) => Ok(value)
        Err(error) => Err(`breaks a condition of {error.type_name}: {error.message}`)

fn other(value: Value, wanted: string) -> string:
    let got = match value:
        None => 'NULL'
        number: int64 => 'an INTEGER'
        real: float64 => 'a REAL'
        text: string => 'a TEXT'
        data: list[byte] => 'a BLOB'
    return `has {got}, which is not {wanted}`

fn whole(value: Value, low: int64, high: int64, wanted: string) -> Result[int64, string]:
    return match value:
        number: int64 => number < low or number > high ? Err(`has a number out of the range of {wanted}`) : Ok(number)
        _ => Err(other(value, wanted))

fn bool_of(value: Value) -> Result[bool, string]:
    let number = try whole(value, 0, 1, 'a bool')
    return Ok(number == 1)

fn byte_of(value: Value) -> Result[byte, string]:
    return Ok(byte(try whole(value, 0, 255, 'a byte')))

fn int8_of(value: Value) -> Result[int8, string]:
    return Ok(int8(try whole(value, -128, 127, 'an int8')))

fn int32_of(value: Value) -> Result[int32, string]:
    return Ok(int32(try whole(value, -2147483648, 2147483647, 'an int32')))

fn int64_of(value: Value) -> Result[int64, string]:
    return match value:
        number: int64 => Ok(number)
        _ => Err(other(value, 'an int64'))

fn float64_of(value: Value) -> Result[float64, string]:
    return match value:
        real: float64 => Ok(real)
        number: int64 => Ok(float64(number))
        _ => Err(other(value, 'a float64'))

fn float32_of(value: Value) -> Result[float32, string]:
    let real = try float64_of(value)
    let number = float32(real)
    let lost = number - number != 0.0 and real - real == 0.0
    return lost ? Err('has a number out of the range of a float32') : Ok(number)

fn string_of(value: Value) -> Result[string, string]:
    return match value:
        text: string => Ok(text)
        _ => Err(other(value, 'a string'))

fn enum_of[T](value: Value) -> Result[T, string]:
    let found: Option[T] = match value:
        text: string => variant_named[T](text)
        _ => None
    return match found:
        None => Err(other(value, variant_names[T]()))
        variant: T => Ok(variant)

fn bytes_of(value: Value) -> Result[list[byte], string]:
    return match value:
        data: list[byte] => Ok(data)
        _ => Err(other(value, 'a list[byte]'))
