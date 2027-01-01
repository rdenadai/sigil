---
sep: 067
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-25
superseded-by:
categories: [system, serialization]
depends-on: [060]
related: [063, 065]
---

# Dates

> **Status:** implemented. Answers #208.

**Guide:** [`std.chrono.date`](../lang/std/chrono/date.md). **Example:** [`29-dates.sl`](../examples/02-intermediate/29-dates.sl).

## Motivation

`std.chrono.time` measures time ([SEP-060](060-time-and-random.md)), but has no day, no month, and no text
for people. Most languages answer with five types and rules for each pair of them. moment.js
answered with one value and words that read like a sentence, and people still copy it.

This SEP does the same: one type, `Date`, and one module, `std.chrono.date`.

## Proposal

```sigil
import std.chrono.date as date
from std.chrono.date import TimeUnit

fn main() -> Result[None, Error]:
    let now = date.now()
    print(now)                                       # 2026-12-24T21:30:00-03:00
    print(now.format('DD/MM/YYYY HH:mm'))            # 24/12/2026 21:30
    print(now.add(3, TimeUnit.Day).from_now())       # in 3 days
    print(date.today().add(1, TimeUnit.Day).at(9, 30))    # tomorrow at 9:30
    print(now.end_of(TimeUnit.Month).day())          # 31

    let birthday = try date.parse('1990-05-17')
    print(now.diff(birthday, TimeUnit.Year))         # 36
    print(birthday < now)                            # true

    let meeting = date.of(2026, 12, 28).at(15)
    print(try meeting.to_zone('Asia/Tokyo'))         # 2026-12-29T03:00:00+09:00
    return Ok(None)
```

A `Date` is a moment, and the time zone in which people read it. A day alone is its midnight.

### Making a date

| Function | Result |
|---|---|
| `now()` | the present moment, in the zone of the computer |
| `today()` | the start of the present day |
| `of(year, month, day)` | that day at midnight; a day that does not exist breaks the contract |
| `parse(text, pattern='')` | `Result[Date, DateError]` |
| `from_timestamp(timestamp)` | the `Date` of a `Timestamp` of `std.chrono.time` |

`parse` without a pattern reads ISO 8601, as databases, JSON, and TOML write it: `2026-12-24`,
`2026-12-24T21:30`, `2026-12-24 21:30:00.250`, and the last two with `Z` or `-03:00`. With a pattern
it reads what `format` writes: `date.parse('24/12/2026', 'DD/MM/YYYY')`. It never guesses whether
`03/04` is in March or in April. What a pattern leaves out on the left is the present one, and on
the right the first one: `DD/MM` is of this year, `HH:mm` of today, and `YYYY` January 1. `YY` reads
69 to 99 as 1969 to 1999, and the others as 2000 to 2068. `MMMM` and `ddd` read the names of every
locale, and a day of the week that is not the one of the date is an error. Without a zone in the
text, the time is of the zone of the computer.

### Working with a date

A `Date` never changes: each method gives a new one.

| Method | Result |
|---|---|
| `add(count, part)`, `subtract(count, part)` | a `Date` that much later or earlier |
| `start_of(part)`, `end_of(part)` | the first or the last moment of its day, month, and so on |
| `at(hour, minute=0, second=0)` | the same day at that time |
| `diff(other, part)` | an `int64`: how many whole parts from `other` to this one |
| `is_same(other, part)` | whether both are in the same day, month, and so on |
| `year()`, `month()`, `day()`, `hour()`, `minute()`, `second()`, `millisecond()` | the numbers, with `month()` from 1 to 12 |
| `weekday()` | 1 for Monday to 7 for Sunday |
| `format(pattern, locale=Locale.En)` | a text for people |
| `from_now(locale=Locale.En)` | `in 3 days`, `2 hours ago`, `just now` |
| `to_utc()`, `to_local()` | the same moment, read in another zone |
| `to_zone(name)` | `Result[Date, DateError]`; the same with a name such as `America/Sao_Paulo` |
| `timestamp()` | the `Timestamp` of `std.chrono.time` |

- **A part** is a variant of the enum `TimeUnit`: `Year`, `Month`, `Week`, `Day`, `Hour`, `Minute`,
  `Second`, or `Millisecond` ([the rule of SEP-042](042-standard-library-modules.md#types)). There
  are no plurals, so each part has one name.
- `<`, `==`, and the others compare the moments, whatever the zones are. A `Date` can be the key of
  a map.
- `print` and templates write ISO 8601, which `parse` reads back. The second has a fraction only when
  there is one, with 3 or 9 digits.
- The years go from 1 to 9999. A result outside of them breaks a contract, and so does `timestamp()`
  outside of 1677 to 2262, where a `Timestamp` ends.

### Patterns

`format` and `parse` have the letters of moment.js:

| Letters | Example | Letters | Example |
|---|---|---|---|
| `YYYY`, `YY` | 2026, 26 | `HH`, `H` | 09, 9 (0 to 23) |
| `MMMM`, `MMM` | December, Dec | `hh`, `h`, `A` | 09, 9 (1 to 12), AM |
| `MM`, `M` | 12, 12 | `mm`, `m` | 05, 5 |
| `DD`, `D` | 24, 24 | `ss`, `s`, `SSS` | 07, 7, 250 |
| `dddd`, `ddd` | Thursday, Thu | `Z` | -03:00 |

Text in brackets stays as it is: `now.format('D [de] MMMM [de] YYYY', locale=Locale.Pt)` gives
`24 de dezembro de 2026`. Another letter outside of brackets breaks the contract, so a wrong
pattern does not print nonsense. The parameter has the type `Pattern = string where ...`
([SEP-048](048-refinement-types.md)), so a wrong constant does not compile.

The locales are `Locale.En` and `Locale.Pt`. They change the names of months and days, and the words of
`from_now`.

### The rules behind the words

- **Months and years** keep the day, or take the last one that exists: January 31 and one month is
  February 28, or 29.
- **Days and weeks** keep the time of the clock. **Hours and smaller parts** are exact lengths. On a
  day with a clock change, `add(1, TimeUnit.Day)` and `add(24, TimeUnit.Hour)` are therefore different.
- **A time that a clock change skips** moves forward by the length of the change. One that happens
  twice is the first of the two.
- `start_of(TimeUnit.Hour)` on a day when the clock goes back is the start of the hour that the moment is in,
  the first or the second one.
- **A week** starts on Monday, as in ISO 8601.
- `diff` counts whole parts and drops the rest, so 36 hours are 1 day. It is negative when `other`
  is later. `diff` and `is_same` read both dates in the zone of the first one.
- `from_now` rounds to the nearest number of the largest part that fits. Under 10 seconds it says
  `just now`.
- There are no leap seconds, as in the clock of the system.

### `DateError`

```sigil
export enum DateReason:
    InvalidText
    UnknownZone

export record DateError:
    reason: DateReason
    message: string
```

`cannot read '31/02/2026' as DD/MM/YYYY: February 2026 has 28 days`

### Dates in files

JSON and CSV have no dates, only texts, and a `Date` goes there as its ISO text. For
[SEP-063](063-json.md) this means one addition: `Date` has `FromJson` and `ToJson`, so a field of a
record can be one.

```sigil
@derive(FromJson, ToJson)
record Order:
    id: int64
    created: Date

let order = try json.parse_as[Order]('{"id": 7, "created": "2026-12-24T21:30:00-03:00"}')
print(order.created.from_now())
```

The type `Json` does not change: `json.parse` gives the text, and `date.parse` reads it. TOML does
the same with its dates.

## Implementation notes

- `src/std/chrono/date.sl` in Sigil: a class with the moment, in seconds and nanoseconds, and its zone.
  The calendar is arithmetic on days. `src/std/chrono/date/zones.sl` has the calendar and the zones, and
  `src/std/chrono/date/patterns.sl` the patterns: the compiler evaluates that small module alone to check a
  constant pattern ([SEP-051](051-compile-time-execution.md)). Programs cannot import these two.
- The only native reads a zone file. A file that is broken counts as none.
- The zones are the files of the system, `/usr/share/zoneinfo`, so that updates of the system
  reach the program. `TZ` and `/etc/localtime` name the local one, and without them it is UTC. A
  small container may have no such files: `to_zone` then gives `UnknownZone`, and UTC and offsets
  work. `TZDIR` names another folder, as for the C library. `TZ` can also have a rule of its own, such as
  `EST5EDT,M3.2.0,M11.1.0`. Each zone is read once.
- Reading the clock or a zone looks outside of the program, so `now`, `today`, `of`, `parse`,
  `from_json`, `from_timestamp`, `from_now`, `to_local`, and `to_zone` are not `pure`. The other methods are.
- As a class, a `Date` does not go to another worker. Send its text or its timestamp.
- Stages: the calendar, patterns, and `from_now` in UTC and with offsets; then the zones; then
  JSON.
- Tests: every day from year 1 to 9999 against Python; every clock change of some zones against
  `zoneinfo`; round trips of `format` and `parse` as property tests.

## Alternatives considered

- **`Date`, `TimeOfDay`, `LocalDateTime`, `ZonedDateTime`, and `TimeZone`**, as in the issue and
  in Java. Each mistake is a type error, and the simplest program needs three of them. The words
  of this SEP cover the usual work.
- **Dates that change**, as in moment.js: `now.add(3, TimeUnit.Day)` also moves `now` there. It is the
  best known source of bugs with it.
- **`add(days=3)`**. As clear, but `start_of` and `diff` would need another way to name the part.
- **A text**, `now.add(3, 'days')` and `locale='pt'`, as in moment.js. Shorter, and the first version
  had it, with a refinement type that found `'dayz'`. But an editor cannot list the values, a list of
  parts needs its type, and other modules use an enum for a choice (#561).
- **Plurals too**, `TimeUnit.Days`. Two names for one part, and a `match` would have to name both.
- **Operators**, `later - earlier`. An operator has one type on both sides
  ([SEP-058](058-core-protocols.md)), and a `Duration` has no months.
- **Inside `std.chrono.time`**, where `now()` already gives a `Timestamp`.

## Decisions

| Question | Decision |
|---|---|
| Locales | `Locale.En` and `Locale.Pt` for now; another one is a small table |
| The first day of a week | Monday, the standard |
| A text without a zone in `parse` | the zone of the computer, as people mean it |

## Not included

- A day or a time without a zone as a type of its own.
- Repeating dates, holidays, work days, and calendars other than ours.
- Locales of the system.

## See also

- [SEP-060: Time and Random Numbers](060-time-and-random.md)
- [SEP-063: JSON](063-json.md)

## Revision history

### Update — 2026-12-28

- Linked dates to timekeeping and to JSON and TOML serialization.
