# `std.chrono.date`: Dates and Time Zones

**Status: implemented.**

`std.chrono.date` has one type, `Date`: a moment, and the time zone in which people read it.

```sigil
import std.chrono.date as date
from std.chrono.date import TimeUnit

fn main() -> Result[None, Error]:
    let now = date.now()
    print(now.format('DD/MM/YYYY HH:mm'))            # 24/12/2026 21:30
    print(now.add(3, TimeUnit.Day).from_now())       # in 3 days
    print(date.today().add(1, TimeUnit.Day).at(9, 30))    # tomorrow at 9:30

    let birthday = try date.parse('1990-05-17')
    print(now.diff(birthday, TimeUnit.Year))         # 36
    return Ok(None)
```

A `Date` never changes. Each method gives a new one, so `now` is the same after `now.add(3, TimeUnit.Day)`.

Run [`29-dates.sl`](../../../examples/02-intermediate/29-dates.sl) for a complete program.

## Making a date

```text
fn now() -> Date
fn today() -> Date
fn of(year: int64, month: int64, day: int64) -> Date
fn parse(text: string, pattern: Pattern = '') -> Result[Date, DateError]
fn from_timestamp(timestamp: Timestamp) -> Date
```

- `today()` is the start of the present day, and `of(2026, 12, 24)` the start of that day. For a time,
  add `.at(9, 30)`.
- `parse` without a pattern reads ISO 8601, as databases, JSON, and TOML write it: `2026-12-24`,
  `2026-12-24T21:30`, `2026-12-24 21:30:00.250`, and the last two with `Z` or `-03:00`.
- `parse` with a [pattern](#patterns) reads what `format` writes: `date.parse('24/12/2026', 'DD/MM/YYYY')`.
- When a text has no zone, its time is of the zone of the computer.
- What a pattern leaves out on the left is the present one, and on the right the first one: `'DD/MM'` is
  of this year, `'HH:mm'` of today, and `'YYYY'` January 1.

A day that does not exist is an error of the program. With constants, it does not compile:

```text
error[E0401]: This call breaks the contract of 'of': requires day <= 29 or month != 2
```

For numbers from a user, call `parse`, which returns a `Result`.

## Moving and comparing

```text
fn add(count: int64, part: TimeUnit) -> Date
fn subtract(count: int64, part: TimeUnit) -> Date
fn at(hour: int64, minute: int64 = 0, second: int64 = 0) -> Date
fn start_of(part: TimeUnit) -> Date
fn end_of(part: TimeUnit) -> Date
fn diff(other: Date, part: TimeUnit) -> int64
fn is_same(other: Date, part: TimeUnit) -> bool
```

`TimeUnit` is an [enum](../../03-advanced/08-enums.md) with `Year`, `Month`, `Week`, `Day`, `Hour`,
`Minute`, `Second`, and `Millisecond`.

- `end_of(TimeUnit.Month)` is the last moment of the month, and `.day()` of it the number of its days.
- `later.diff(earlier, TimeUnit.Day)` counts whole parts and drops the rest: 36 hours are 1 day. It is negative
  when the other date is later. `diff` and `is_same` read both dates in the zone of the first one.
- `<`, `==`, and the others compare the moments, whatever the zones are. A `Date` can be the key of a map.
- January 31 and one month is February 28, or 29: the last day that exists.
- A week starts on Monday.

These methods are behind `<`, `==`, map keys, `clone(date)`, and `print`. A program seldom calls them:

```text
fn compare(other: Date) -> int32
fn equals(other: Date) -> bool
fn hash() -> int64
fn clone() -> Date
fn to_string() -> string
```

## Reading the numbers

```text
fn year() -> int64
fn month() -> int64
fn day() -> int64
fn weekday() -> int64
fn hour() -> int64
fn minute() -> int64
fn second() -> int64
fn millisecond() -> int64
fn timestamp() -> Timestamp
```

`month()` goes from 1 to 12, and `weekday()` from 1 for Monday to 7 for Sunday. `timestamp()` gives the
`Timestamp` of [`std.chrono.time`](time.md#the-date-timestamp), whose years go from 1677 to 2262.

## Patterns

```text
fn format(pattern: Pattern, locale: Locale = Locale.En) -> string
```

| Letters | Example | Letters | Example |
|---|---|---|---|
| `YYYY`, `YY` | 2026, 26 | `HH`, `H` | 09, 9 (0 to 23) |
| `MMMM`, `MMM` | December, Dec | `hh`, `h`, `A` | 09, 9 (1 to 12), AM |
| `MM`, `M` | 12, 12 | `mm`, `m` | 05, 5 |
| `DD`, `D` | 24, 24 | `ss`, `s`, `SSS` | 07, 7, 250 |
| `dddd`, `ddd` | Thursday, Thu | `Z` | -03:00 |

Put your own words in brackets. The locale is `Locale.En` or `Locale.Pt`:

```sigil
print(now.format('D [de] MMMM [de] YYYY', locale=Locale.Pt))    # 24 de dezembro de 2026
```

Another letter is an error, and with a constant it does not compile. `parse` knows the names of both
locales. It reads two digits for `YY`: 69 to 99 are 1969 to 1999, and the others are 2000 to 2068.

`print` and templates write ISO 8601, with every digit of the second: `2026-12-24T21:30:00.250-03:00`.
`parse` reads this text back to an equal date.

## How long ago

```text
fn from_now(locale: Locale = Locale.En) -> string
```

It gives `in 3 days`, `2 hours ago`, or, for less than 10 seconds, `just now`. In Portuguese these are
`em 3 dias`, `há 2 horas`, and `agora mesmo`. The number is of the largest part that fits, rounded.

## Time zones

```text
fn to_utc() -> Date
fn to_local() -> Date
fn to_zone(name: string) -> Result[Date, DateError]
```

Each gives the same moment, read in another zone:

```sigil
let meeting = date.of(2026, 12, 28).at(15)
print(try meeting.to_zone('Asia/Tokyo'))    # 2026-12-29T03:00:00+09:00
```

The names and the rules come from the files of the system, in `/usr/share/zoneinfo` or in the folder of
the variable `TZDIR`. The zone of the computer is the one of the variable `TZ`, or else of
`/etc/localtime`, or else UTC. A small container may have no such files. Install its package `tzdata`, or
use UTC.

In some zones the clock changes twice a year:

- Days, weeks, months, and years keep the time of the clock. Hours and smaller parts are exact lengths.
  So `add(1, TimeUnit.Day)` and `add(24, TimeUnit.Hour)` are different on such a day.
- A time that the change skips moves forward by the length of the change. One that happens twice is the
  first of the two.

A program reads the zone of the computer once, when it first needs it.

## Dates in documents

```text
fn to_json() -> Json
static fn from_json(value: Json) -> Result[Date, JsonError]
```

In JSON and TOML, a date is a text for Sigil. A `Date` has `FromJson` and `ToJson`
([`std.formats.json`](../formats/json.md#records)), so a field of a record can be one. It goes to the document as the text
that `print` writes, and `parse` without a pattern reads it:

```sigil
import std.chrono.date as date
import std.formats.json as json
from std.chrono.date import Date
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Order:
    id: int64
    created: Date

fn main() -> Result[None, Error]:
    let order = try json.parse_as[Order]('{"id": 7, "created": "2026-12-24T21:30:00-03:00"}')
    print(order.created.year())    # 2026
    print(try json.dump(order))    # {"id":7,"created":"2026-12-24T21:30:00-03:00"}
    return Ok(None)
```

A wrong text is an error that says where: `created: cannot read '24/12' as ISO 8601: expected 4 digits
but got '24/12'`. For another form, make the field a `string`, and use `parse` with a pattern.

## `DateError`

A record with a `reason: DateReason` and a `message: string`. The reasons are `InvalidText` and
`UnknownZone`. `main` can return it as an `Error`.

```text
cannot read '31/02/2026' as DD/MM/YYYY: February 2026 has 28 days
```

## Rules

- The years go from 1 to 9999. A result outside of them stops the program.
- There are no leap seconds.
- `now`, `today`, `of`, `parse`, `from_json`, `from_timestamp`, `from_now`, `to_local`, and `to_zone` read the clock or
  a zone, so they are not [`pure`](../../04-expert/12-pure-functions.md). The other methods are.
- A `Date` does not go to a [worker](../concurrent/worker.md). Send its text or its timestamp.

[Standard library](../README.md)

Designed in: [SEP-067: Dates](../../../proposals/067-dates.md).
