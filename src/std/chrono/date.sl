module std.chrono.date

import std.formats.encoding as encoding
import std.chrono.time as time
from std.chrono.time import Timestamp
from std.chrono.date.patterns import Pattern, Piece, pieces
from std.chrono.date.zones import Civil, civil, clock_seconds, days_to, floor_of, in_calendar, month_length
from std.chrono.date.zones import months_later
from std.chrono.date.zones import DAY, HOUR, MINUTE, seconds_of, TimeUnit, weekday_of, Zone, fixed_zone, local_zone
from std.chrono.date.zones import named_zone
from std.formats.json import Json, JsonError

export Pattern
export TimeUnit

# `InvalidText`: a text that is not a date. `UnknownZone`: the computer has no zone with this name.
export enum DateReason:
    InvalidText
    UnknownZone

export record DateError:
    reason: DateReason
    message: string

# The language of the names of months and days, and of `from_now`
export enum Locale:
    En
    Pt

const SECOND: int64 = 1000000000  # in nanoseconds

# Most parts of a date with two digits are not here, and need no padding.
const SMALL = ['00', '01', '02', '03', '04', '05', '06', '07', '08', '09']

const MONTHS = [
    'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November',
    'December'
]
const MONTHS_PT = [
    'janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro',
    'dezembro'
]
const SHORT_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const SHORT_MONTHS_PT = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
const WEEKDAYS_PT = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
const SHORT_WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const SHORT_WEEKDAYS_PT = ['seg', 'ter', 'qua', 'qui', 'sex', 'sáb', 'dom']

# From the largest, as `distance_text` tries them
const PARTS = [
    TimeUnit.Year, TimeUnit.Month, TimeUnit.Week, TimeUnit.Day, TimeUnit.Hour, TimeUnit.Minute, TimeUnit.Second
]
const PARTS_EN = ['year', 'month', 'week', 'day', 'hour', 'minute', 'second']
const PARTS_PT = ['ano', 'mês', 'semana', 'dia', 'hora', 'minuto', 'segundo']
const MANY_PARTS_PT = ['anos', 'meses', 'semanas', 'dias', 'horas', 'minutos', 'segundos']

# A moment, and the zone in which people read it. No method changes it.
export class Date:
    # Seconds since 1970 in UTC, and the same moment as the clock of the zone shows it.
    moment: int64
    clock: int64 = 0
    nanoseconds: int64
    zone: Zone

    fn new(moment: int64, nanoseconds: int64, zone: Zone):
        self.moment = moment
        self.clock := in_calendar(moment + zone.offset(moment))
        self.nanoseconds = nanoseconds
        self.zone = zone

    pub fn year(self) -> int64:
        return civil(self.clock // DAY).year

    pub fn month(self) -> int64:
        return civil(self.clock // DAY).month

    pub fn day(self) -> int64:
        return civil(self.clock // DAY).day

    pub fn hour(self) -> int64:
        return self.clock % DAY // HOUR

    pub fn minute(self) -> int64:
        return self.clock % HOUR // MINUTE

    pub fn second(self) -> int64:
        return self.clock % MINUTE

    pub fn millisecond(self) -> int64:
        return self.nanoseconds // 1000000

    # 1 for Monday to 7 for Sunday
    pub fn weekday(self) -> int64:
        return weekday_of(self.clock // DAY)

    pub fn add(self, count: int64, part: TimeUnit) -> Date:
        if count == 0:
            return self
        if part == TimeUnit.Year:
            return self.on(months_later(self.clock, 12 * count))
        if part == TimeUnit.Month:
            return self.on(months_later(self.clock, count))
        if part == TimeUnit.Week:
            return self.on(self.clock + 7 * DAY * count)
        if part == TimeUnit.Day:
            return self.on(self.clock + DAY * count)
        if part == TimeUnit.Millisecond:
            let total = self.nanoseconds + count % 1000 * 1000000
            return Date(self.moment + count // 1000 + total // SECOND, total % SECOND, self.zone)
        return Date(self.moment + count * seconds_of(part), self.nanoseconds, self.zone)

    pub fn subtract(self, count: int64, part: TimeUnit) -> Date:
        return self.add(-count, part)

    # The first moment of its year, month, and so on
    pub fn start_of(self, part: TimeUnit) -> Date:
        if part == TimeUnit.Millisecond:
            return Date(self.moment, self.nanoseconds - self.nanoseconds % 1000000, self.zone)
        return Date(self.start(part), 0, self.zone)

    # The last nanosecond of its year, month, and so on
    pub fn end_of(self, part: TimeUnit) -> Date:
        if part == TimeUnit.Millisecond:
            return Date(self.moment, self.nanoseconds - self.nanoseconds % 1000000 + 999999, self.zone)
        return Date(self.start_of_next(part) - 1, SECOND - 1, self.zone)

    pub fn at(self, hour: int64, minute: int64 = 0, second: int64 = 0) -> Date:
        requires 0 <= hour <= 23
        requires 0 <= minute <= 59
        requires 0 <= second <= 59
        let midnight = self.clock - self.clock % DAY
        return Date(self.zone.moment_of(midnight + clock_seconds(hour, minute, second)), 0, self.zone)

    # How many whole parts there are from `other` to this one, negative when `other` is later
    pub fn diff(self, other: Date, part: TimeUnit) -> int64:
        let there = Date(other.moment, other.nanoseconds, self.zone)
        return self < there ? -self.parts_until(there, part) : there.parts_until(self, part)

    pub fn is_same(self, other: Date, part: TimeUnit) -> bool:
        return self.start_of(part).equals(Date(other.moment, other.nanoseconds, self.zone).start_of(part))

    pub fn format(self, pattern: Pattern, locale: Locale = Locale.En) -> string:
        let written: list[string] = []
        for piece in pieces(pattern):
            written.append(piece.is_text ? piece.text : self.written(piece.text, locale))
        return ''.join(written)

    # How far this moment is from the present one: `in 3 days`, `2 hours ago`, `just now`
    pub fn from_now(self, locale: Locale = Locale.En) -> string:
        let present = now()
        # Whole seconds: `now().add(1, TimeUnit.Month)` is some microseconds later already less than a month away.
        let seconds = (self.diff(present, TimeUnit.Millisecond) + 500) // 1000
        if -10 < seconds < 10:
            return locale == Locale.Pt ? 'agora mesmo' : 'just now'
        let start = Date(present.moment, present.nanoseconds, self.zone)
        let shown = distance_text(start, start.add(seconds, TimeUnit.Second), locale)
        if locale == Locale.Pt:
            return seconds > 0 ? `em {shown}` : `há {shown}`
        return seconds > 0 ? `in {shown}` : `{shown} ago`

    pub fn to_utc(self) -> Date:
        return Date(self.moment, self.nanoseconds, fixed_zone(0))

    pub fn to_local(self) -> Date:
        return Date(self.moment, self.nanoseconds, local_zone())

    # The same moment in a zone with a name, such as `America/Sao_Paulo`
    pub fn to_zone(self, name: string) -> Result[Date, DateError]:
        let zone = named_zone(name)
        if zone is Zone:
            return Ok(Date(self.moment, self.nanoseconds, zone))
        return Err(DateError { reason: DateReason.UnknownZone, message: `this computer has no time zone '{name}'` })

    pub fn timestamp(self) -> Timestamp:
        requires -9223372036 <= self.moment < 9223372036, 'the years of a Timestamp go from 1677 to 2262'
        return time.at(time.nanoseconds(self.moment * SECOND + self.nanoseconds))

    pub fn compare(self, other: Date) -> int32:
        if self.moment != other.moment:
            return self.moment.compare(other.moment)
        return self.nanoseconds.compare(other.nanoseconds)

    pub fn equals(self, other: Date) -> bool:
        return self.compare(other) == 0

    pub fn hash(self) -> int64:
        return hash((self.moment, self.nanoseconds))

    # Nothing changes a date, so its copy can share the zone.
    pub fn clone(self) -> Date:
        return Date(self.moment, self.nanoseconds, self.zone)

    # ISO 8601, with a fraction only when there is one, and `Z` in UTC
    pub fn to_string(self) -> string:
        let fraction = ''
        if self.nanoseconds % 1000000 != 0:
            fraction := `.{padded(self.nanoseconds, 9)}`
        else if self.nanoseconds != 0:
            fraction := `.{padded(self.millisecond(), 3)}`
        let zone = self.zone.is_utc() ? 'Z' : offset_text(self.clock - self.moment)
        return `{self.format('YYYY-MM-DD[T]HH:mm:ss')}{fraction}{zone}`

    # The text of `to_string`, which `from_json` reads back
    pub fn to_json(self) -> Json:
        return self.to_string()

    pub static fn from_json(value: Json) -> Result[Date, JsonError]:
        return match parse(try string.from_json(value)):
            Ok(day) => Ok(day)
            Err(error) => Err(JsonError { message: error.message })

    # The same time of day as this one, where the clock shows `clock`
    fn on(self, clock: int64) -> Date:
        return Date(self.zone.moment_of(in_calendar(clock)), self.nanoseconds, self.zone)

    fn start(self, part: TimeUnit) -> int64:
        let first = floor_of(self.clock, part)
        # The clock can show the same hour twice. This is the start of the one that the moment is in.
        let near = self.moment - (self.clock - first)
        if is_exact(part) and self.zone.offset(near) == self.clock - self.moment:
            return near
        return self.zone.first_moment_of(first)

    fn start_of_next(self, part: TimeUnit) -> int64:
        let first = floor_of(self.clock, part)
        if is_exact(part):
            let near = self.moment - (self.clock - first) + seconds_of(part)
            if self.zone.offset(near - 1) == self.clock - self.moment:
                return near
            return self.zone.first_moment_of(first + seconds_of(part))
        if part == TimeUnit.Year:
            return self.zone.first_moment_of(months_later(first, 12))
        if part == TimeUnit.Month:
            return self.zone.first_moment_of(months_later(first, 1))
        return self.zone.first_moment_of(first + (part == TimeUnit.Week ? 7 * DAY : DAY))

    # The whole parts from this date to a later one of the same zone
    fn parts_until(self, later: Date, part: TimeUnit) -> int64:
        let since = later.nanoseconds - self.nanoseconds
        if part == TimeUnit.Year:
            return self.parts_until(later, TimeUnit.Month) // 12
        if part == TimeUnit.Month:
            let start = civil(self.clock // DAY)
            let end = civil(later.clock // DAY)
            let months = 12 * (end.year - start.year) + end.month - start.month
            let left = later.clock - months_later(self.clock, months)
            return max(months - int64(left < 0 or left == 0 and since < 0 ? 1 : 0), int64(0))
        if part == TimeUnit.Day or part == TimeUnit.Week:
            let seconds = later.clock - self.clock - int64(since < 0 ? 1 : 0)
            # A day in which the clock goes back is not over before it began.
            return max(seconds // (part == TimeUnit.Day ? DAY : 7 * DAY), int64(0))
        if part == TimeUnit.Millisecond:
            return (later.moment - self.moment) * 1000 + since // 1000000
        return (later.moment - self.moment - int64(since < 0 ? 1 : 0)) // seconds_of(part)

    fn written(self, letters: string, locale: Locale) -> string:
        let day = civil(self.clock // DAY)
        let half = (self.hour() + 11) % 12 + 1
        return match letters:
            'YYYY' => padded(day.year, 4)
            'YY' => padded(day.year % 100, 2)
            'MMMM' => (locale == Locale.Pt ? MONTHS_PT : MONTHS).get(day.month - 1)
            'MMM' => (locale == Locale.Pt ? SHORT_MONTHS_PT : SHORT_MONTHS).get(day.month - 1)
            'MM' => padded(day.month, 2)
            'M' => string(day.month)
            'DD' => padded(day.day, 2)
            'D' => string(day.day)
            'dddd' => (locale == Locale.Pt ? WEEKDAYS_PT : WEEKDAYS).get(self.weekday() - 1)
            'ddd' => (locale == Locale.Pt ? SHORT_WEEKDAYS_PT : SHORT_WEEKDAYS).get(self.weekday() - 1)
            'HH' => padded(self.hour(), 2)
            'H' => string(self.hour())
            'hh' => padded(half, 2)
            'h' => string(half)
            'A' => self.hour() < 12 ? 'AM' : 'PM'
            'mm' => padded(self.minute(), 2)
            'm' => string(self.minute())
            'ss' => padded(self.second(), 2)
            's' => string(self.second())
            'SSS' => padded(self.millisecond(), 3)
            _ => offset_text(self.clock - self.moment)

export fn now() -> Date:
    return from_timestamp(time.now())

# The start of the present day
export fn today() -> Date:
    return now().start_of(TimeUnit.Day)

# A day at midnight, in the zone of the computer
export fn of(year: int64, month: int64, day: int64) -> Date:
    requires 1 <= year <= 9999
    requires 1 <= month <= 12
    requires 1 <= day <= 31
    requires day <= 30 or month != 4 and month != 6 and month != 9 and month != 11, 'this month has 30 days'
    requires day <= 29 or month != 2, 'February has 28 or 29 days'
    requires day <= 28 or month != 2 or year % 4 == 0 and (year % 100 != 0 or year % 400 == 0), 'February has 28 days in this year'
    let zone = local_zone()
    return Date(zone.moment_of(days_to(year, month, day) * DAY), 0, zone)

export fn from_timestamp(timestamp: Timestamp) -> Date:
    let count = timestamp.since_epoch().nanoseconds()
    return Date(count // SECOND, count % SECOND, local_zone())

# Without a pattern, ISO 8601. Without a zone in the text, the zone of the computer.
export fn parse(text: string, pattern: Pattern = '') -> Result[Date, DateError]:
    let reader = Reader(encoding.utf8(text))
    if pattern == '':
        reader.read_iso()
    else:
        for piece in pieces(pattern):
            reader.read(piece)
    reader.finish()
    if reader.problem == '':
        return Ok(reader.date())
    let form = pattern == '' ? 'ISO 8601' : pattern
    return Err(DateError { reason: DateReason.InvalidText, message: `cannot read '{text}' as {form}: {reader.problem}` })

# Reads a text from left to right. After a problem, nothing else is read.
class Reader:
    data: list[byte]
    at: int64 = 0
    problem: string = ''
    year: int64 = -1
    month: int64 = -1
    day: int64 = -1
    weekday: int64 = -1
    hour: int64 = -1
    # From 1 to 12, with 0 for AM and 1 for PM
    clock_hour: int64 = -1
    half: int64 = -1
    minute: int64 = 0
    second: int64 = 0
    nanoseconds: int64 = 0
    offset: Option[int64] = None

    fn new(data: list[byte]):
        self.data = data

    fn next_is(self, symbol: byte) -> bool:
        return self.problem == '' and self.at < self.data.len() and self.data.get(self.at) == symbol

    fn expected(self, wanted: string) -> None:
        if self.problem != '':
            return
        let rest: list[byte] = []
        for at in self.at..self.data.len():
            rest.append(self.data.get(at))
        let found = rest.len() == 0 ? 'the end' : `'{encoding.from_utf8_lossy(rest)}'`
        self.problem := `expected {wanted} but got {found}`

    fn digit(self) -> int64:
        if self.problem != '' or self.at == self.data.len():
            return -1
        let found = int64(self.data.get(self.at)) - 48
        return 0 <= found <= 9 ? found : -1

    fn number(self, least: int64, most: int64) -> int64:
        let start = self.at
        let total: int64 = 0
        loop self.at - start < most and self.digit() >= 0:
            total := total * 10 + self.digit()
            self.at += 1
        if self.at - start < least:
            self.at := start
            self.expected(least == 1 ? 'a number' : `{least} digits`)
        return total

    fn skip(self, text: string) -> bool:
        if self.problem != '':
            return false
        let at = self.at
        for symbol in text:
            let code = int32(symbol)
            if code >= 0x80:
                return self.skip_bytes(text)
            if at >= self.data.len() or int32(self.data.get(at)) != code:
                return false
            at += 1
        self.at := at
        return true

    # A token with bytes outside ASCII, as the names of months and days in Portuguese.
    fn skip_bytes(self, text: string) -> bool:
        let wanted = encoding.utf8(text)
        if self.at + wanted.len() > self.data.len():
            return false
        for index, value in wanted:
            if self.data.get(self.at + index) != value:
                return false
        self.at += wanted.len()
        return true

    fn need(self, text: string) -> None:
        if not self.skip(text):
            self.expected(`'{text}'`)

    # The place of a name in one of the lists, from 1
    fn name(self, wanted: string, names: list[string], other_names: list[string]) -> int64:
        for list_of_names in [names, other_names]:
            for index, name in list_of_names:
                if self.skip(name):
                    return index + 1
        self.expected(wanted)
        return -1

    fn read_iso(self) -> None:
        self.year := self.number(4, 4)
        self.need('-')
        self.month := self.number(2, 2)
        self.need('-')
        self.day := self.number(2, 2)
        if self.at == self.data.len():
            return
        if not self.skip('T') and not self.skip(' '):
            self.expected(`'T'`)
        self.hour := self.number(2, 2)
        self.need(':')
        self.minute := self.number(2, 2)
        if self.skip(':'):
            self.second := self.number(2, 2)
            if self.skip('.'):
                let start = self.at
                self.nanoseconds := self.number(1, 9)
                for _ in (self.at - start)..9:
                    self.nanoseconds := self.nanoseconds * 10
        if self.problem == '' and self.at < self.data.len():
            self.read_offset()

    fn read_offset(self) -> None:
        if self.skip('Z'):
            self.offset := 0
            return
        let is_negative = self.skip('-')
        if not is_negative and not self.skip('+'):
            self.expected('a time zone')
        let hours = self.number(2, 2)
        self.need(':')
        let minutes = self.number(2, 2)
        # Some zones had seconds, before there was a time for everybody.
        let seconds = self.next_is(b':') and self.skip(':') ? self.number(2, 2) : 0
        self.check('hour of the time zone', hours, 0, 23)
        self.check('minute of the time zone', minutes, 0, 59)
        self.check('second of the time zone', seconds, 0, 59)
        let size = clock_seconds(hours, minutes, seconds)
        self.offset := is_negative ? -size : size

    fn read(self, piece: Piece) -> None:
        if piece.is_text:
            self.need(piece.text)
            return
        match piece.text:
            'YYYY' => self.year := self.number(4, 4)
            'YY' => self.year := century(self.number(2, 2))
            'MMMM' => self.month := self.name('a month', MONTHS, MONTHS_PT)
            'MMM' => self.month := self.name('a month', SHORT_MONTHS, SHORT_MONTHS_PT)
            'MM' => self.month := self.number(2, 2)
            'M' => self.month := self.number(1, 2)
            'DD' => self.day := self.number(2, 2)
            'D' => self.day := self.number(1, 2)
            'dddd' => self.weekday := self.name('a day of the week', WEEKDAYS, WEEKDAYS_PT)
            'ddd' => self.weekday := self.name('a day of the week', SHORT_WEEKDAYS, SHORT_WEEKDAYS_PT)
            'HH' => self.hour := self.number(2, 2)
            'H' => self.hour := self.number(1, 2)
            'hh' => self.clock_hour := self.number(2, 2)
            'h' => self.clock_hour := self.number(1, 2)
            'A' => self.half := self.name('AM or PM', ['AM', 'PM'], []) - 1
            'mm' => self.minute := self.number(2, 2)
            'm' => self.minute := self.number(1, 2)
            'ss' => self.second := self.number(2, 2)
            's' => self.second := self.number(1, 2)
            'SSS' => self.nanoseconds := self.number(3, 3) * 1000000
            _ => self.read_offset()

    fn check(self, name: string, value: int64, least: int64, most: int64) -> None:
        if self.problem == '' and not (least <= value <= most):
            self.problem := `the {name} is {value}, and goes from {least} to {most}`

    # Complete the parts that the text does not have, and refuse those that do not exist.
    fn finish(self) -> None:
        if self.at < self.data.len():
            self.expected('the end')
        if self.problem != '':
            return
        if self.clock_hour >= 0:
            self.check('hour', self.clock_hour, 1, 12)
            self.hour := self.half < 0 ? self.clock_hour : self.clock_hour % 12 + 12 * self.half
        # What is missing on the left is the present one, and on the right the first: '24/12' is of this year.
        if self.year < 0:
            let present = today()
            self.year := present.year()
            if self.month < 0:
                self.month := present.month()
                if self.day < 0:
                    self.day := present.day()
        self.hour := max(self.hour, int64(0))
        self.month := self.month < 0 ? 1 : self.month
        self.day := self.day < 0 ? 1 : self.day
        self.check('year', self.year, 1, 9999)
        self.check('month', self.month, 1, 12)
        self.check('hour', self.hour, 0, 23)
        self.check('minute', self.minute, 0, 59)
        self.check('second', self.second, 0, 59)
        if self.problem != '':
            return
        let days = month_length(self.year, self.month)
        let weekday = weekday_of(days_to(self.year, self.month, self.day))
        if not (1 <= self.day <= days):
            self.problem := `{MONTHS.get(self.month - 1)} {self.year} has {days} days`
        else if self.weekday > 0 and self.weekday != weekday:
            self.problem := `this day is a {WEEKDAYS.get(weekday - 1)}`

    fn date(self) -> Date:
        let zone = self.offset is None ? local_zone() : fixed_zone(self.offset ?? 0)
        let clock = days_to(self.year, self.month, self.day) * DAY + clock_seconds(self.hour, self.minute, self.second)
        return Date(zone.moment_of(clock), self.nanoseconds, zone)

# As people write years with two digits: 69 is 1969, and 68 is 2068.
pure fn century(year: int64) -> int64:
    return year < 69 ? 2000 + year : 1900 + year

# An exact length of time. The others keep the time of the clock.
pure fn is_exact(part: TimeUnit) -> bool:
    return part == TimeUnit.Hour or part == TimeUnit.Minute or part == TimeUnit.Second

pure fn padded(number: int64, width: int64) -> string:
    if width == 2 and 0 <= number < 10:
        return SMALL.get(number)
    let text = string(number)
    loop text.len() < width:
        text := `0{text}`
    return text

pure fn offset_text(offset: int64) -> string:
    let size = abs(offset)
    let seconds = size % MINUTE == 0 ? '' : `:{padded(size % MINUTE, 2)}`
    return `{offset < 0 ? '-' : '+'}{padded(size // HOUR, 2)}:{padded(size % HOUR // MINUTE, 2)}{seconds}`

# A length of time in the largest part that fits, rounded: `3 days`
fn distance_text(one: Date, other: Date, locale: Locale) -> string:
    let first = one < other ? one : other
    let last = one < other ? other : one
    let place: int64 = 0
    loop place < 6 and first.parts_until(last, PARTS.get(place)) == 0:
        place += 1
    let part = PARTS.get(place)
    let count = first.parts_until(last, part)
    let below = first.add(count, part)
    if last.moment - below.moment >= first.add(count + 1, part).moment - last.moment:
        count += 1
    # 59 minutes and 40 seconds are 1 hour, and not 60 minutes.
    if place > 0 and first.add(count, part) >= first.add(1, PARTS.get(place - 1)):
        count := 1
        place -= 1
    if locale == Locale.Pt:
        return `{count} {(count == 1 ? PARTS_PT : MANY_PARTS_PT).get(place)}`
    return `{count} {PARTS_EN.get(place)}{count == 1 ? '' : 's'}`
