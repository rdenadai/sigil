# Compute with dates, write them for people, and read them back.

import std.chrono.date as date
import std.formats.json as json
from std.chrono.date import Date, Locale, TimeUnit
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Order:
    id: int64
    created: Date

# A person has a birthday each year. The one of February 29 is on the 28th in most years.
fn next_birthday(born: Date, today: Date) -> Date:
    let next = born.add(today.year() - born.year(), TimeUnit.Year)
    return next < today ? next.add(1, TimeUnit.Year) : next

fn show(text: string, pattern: date.Pattern) -> None:
    match date.parse(text, pattern):
        Ok(found) => print(found.format('dddd, D MMMM YYYY'))
        Err(error) => print(error.message)

fn main() -> Result[None, Error]:
    # `date.now()` gives the present moment. This one gives the same output each time.
    let now = try date.parse('2026-12-24T21:30:00-03:00')
    print(now)
    print(now.format('DD/MM/YYYY HH:mm'))
    print(now.format('D [de] MMMM [de] YYYY', locale=Locale.Pt))
    print(now.to_utc())

    # Each method gives a new date.
    print(now.add(1, TimeUnit.Day).at(9, 30))
    print(now.start_of(TimeUnit.Week).format('ddd D MMM'))
    print(now.end_of(TimeUnit.Month).day())
    print(now.add(2, TimeUnit.Month).format('YYYY-MM-DD'))

    # January 31 and one month is the last day of February.
    print(date.of(2028, 1, 31).add(1, TimeUnit.Month).format('YYYY-MM-DD'))

    let born = try date.parse('1992-02-29T00:00:00-03:00')
    print(now.diff(born, TimeUnit.Year))
    print(next_birthday(born, now).format('YYYY-MM-DD'))
    print(born < now)

    show('24/12/2026', 'DD/MM/YYYY')
    show('31/02/2026', 'DD/MM/YYYY')

    # In a document, a date is its text.
    let order = try json.parse_as[Order]('{"id": 7, "created": "2026-12-24T21:30:00-03:00"}')
    print(order.created == now)
    print(try json.dump(Order { id: 8, created: order.created.add(1, TimeUnit.Week) }))

    # How far a date is from the present
    print(date.now().add(3, TimeUnit.Day).from_now())
    print(date.now().subtract(2, TimeUnit.Hour).from_now(locale=Locale.Pt))
    return Ok(None)
