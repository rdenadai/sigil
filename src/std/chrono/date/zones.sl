# The calendar and the time zones of std.chrono.date, which has the public functions.
module std.chrono.date.zones

import std.formats.encoding as encoding
import std.system.env as env
from std.chrono.date.patterns import is_letter

export const MINUTE: int64 = 60
export const HOUR: int64 = 3600
export const DAY: int64 = 86400
const FIRST_DAY: int64 = -719162  # January 1 of the year 1, counted from 1970
const LAST_DAY: int64 = 2932896  # December 31 of the year 9999

export enum TimeUnit:
    Year
    Month
    Week
    Day
    Hour
    Minute
    Second
    Millisecond

export pure fn seconds_of(part: TimeUnit) -> int64:
    return match part:
        TimeUnit.Hour => HOUR
        TimeUnit.Minute => MINUTE
        _ => 1

# The calendar. A day is a number that counts from January 1, 1970.
export record Civil:
    year: int64
    month: int64
    day: int64

# Both count years from March, so that February 29 is the last day of one, in cycles of 400 years or 146097 days.
export pure fn days_to(year: int64, month: int64, day: int64) -> int64:
    let from_march = month > 2 ? year : year - 1
    let day_of_year = (153 * ((month + 9) % 12) + 2) // 5 + day - 1
    return 365 * from_march + from_march // 4 - from_march // 100 + from_march // 400 + day_of_year - 719468

export pure fn civil(day: int64) -> Civil:
    let from_start = day + 719468
    let day_of_cycle = from_start % 146097
    let years = (day_of_cycle - day_of_cycle // 1460 + day_of_cycle // 36524 - day_of_cycle // 146096) // 365
    let day_of_year = day_of_cycle - (365 * years + years // 4 - years // 100)
    let month = (5 * day_of_year + 2) // 153
    let january = from_start // 146097 * 400 + years + 1
    let first = (153 * month + 2) // 5
    return Civil { year: month < 10 ? january - 1 : january, month: (month + 2) % 12 + 1, day: day_of_year - first + 1 }

export pure fn weekday_of(day: int64) -> int64:
    return (day + 3) % 7 + 1

export pure fn month_length(year: int64, month: int64) -> int64:
    return days_to(year + month // 12, month % 12 + 1, 1) - days_to(year, month, 1)

export pure fn clock_seconds(hour: int64, minute: int64, second: int64) -> int64:
    return hour * HOUR + minute * MINUTE + second

# The years go from 1 to 9999.
export pure fn in_calendar(clock: int64) -> int64:
    requires FIRST_DAY <= clock // DAY <= LAST_DAY, 'the years of a date go from 1 to 9999'
    return clock

# The same day and time in another month, or the last day that this month has. The result can be after the year 9999.
export pure fn months_later(clock: int64, months: int64) -> int64:
    let start = civil(clock // DAY)
    let total = start.year * 12 + start.month - 1 + months
    let year = total // 12
    let month = total % 12 + 1
    return days_to(year, month, min(start.day, month_length(year, month))) * DAY + clock % DAY

export pure fn floor_of(clock: int64, part: TimeUnit) -> int64:
    let day = clock // DAY
    let date = civil(day)
    return match part:
        TimeUnit.Year => days_to(date.year, 1, 1) * DAY
        TimeUnit.Month => days_to(date.year, date.month, 1) * DAY
        TimeUnit.Week => (day - weekday_of(day) + 1) * DAY
        TimeUnit.Day => day * DAY
        _ => clock - clock % seconds_of(part)

# How far the clocks of a place are from UTC, in seconds. `offsets` has one more than `changes`: what was before them.
export class Zone:
    changes: list[int64]
    offsets: list[int64]
    rule: Option[Rule]

    fn new(changes: list[int64], offsets: list[int64], rule: Option[Rule]):
        self.changes = changes
        self.offsets = offsets
        self.rule = rule

    pub fn is_utc(self) -> bool:
        let rule = self.rule
        return self.offsets == [int64(0)] and (not (rule is Rule) or rule.standard == 0 and rule.summer == 0)

    pub fn offset(self, moment: int64) -> int64:
        let low: int64 = 0
        let high = self.changes.len()
        loop low < high:
            let middle = (low + high) // 2
            if self.changes.get(middle) <= moment:
                low := middle + 1
            else:
                high := middle
        let rule = self.rule
        if rule is Rule and low == self.changes.len():
            return rule.offset(moment)
        return self.offsets.get(low)

    # The moment when the clock shows `clock`: the first one, and later by the length of the change when it skips that.
    pub fn moment_of(self, clock: int64) -> int64:
        let before = self.offset(clock - DAY)
        if self.offset(clock - before) == before:
            return clock - before
        let after = self.offset(clock + DAY)
        return clock - (self.offset(clock - after) == after ? after : before)

    # The first moment when the clock shows `clock` or more
    pub fn first_moment_of(self, clock: int64) -> int64:
        let found = self.moment_of(clock)
        if found + self.offset(found) == clock:
            return found
        # The clock skips it, so the first one is the moment of the change.
        let low = clock - self.offset(clock + DAY)
        let high = found
        loop high - low > 1:
            let middle = (low + high) // 2
            if middle + self.offset(middle) < clock:
                low := middle
            else:
                high := middle
        return high

export fn fixed_zone(offset: int64) -> Zone:
    return Zone([], [offset], None)

# The zones that the program has used. Each file is read once.
let zones: map[string, Zone] = {}

export fn local_zone() -> Zone:
    if not zones.contains(''):
        zones.set('', read_local_zone())
    return zones.get('', fixed_zone(0))

fn read_local_zone() -> Zone:
    let setting = env.get('TZ')
    if not (setting is string):
        return zone_of_file('/etc/localtime') ?? fixed_zone(0)
    let name = setting.replace(':', '')
    if name.starts_with('/'):
        return zone_of_file(name) ?? fixed_zone(0)
    let found = named_zone(name)
    if found is Zone:
        return found
    let rule = rule_of(encoding.utf8(setting))
    return rule is Rule ? Zone([], [rule.standard], rule) : fixed_zone(0)

export fn named_zone(name: string) -> Option[Zone]:
    if name == 'UTC':
        return fixed_zone(0)
    if not is_zone_name(name):
        return None
    if not zones.contains(name):
        let found = zone_of_file(`{env.get('TZDIR') ?? '/usr/share/zoneinfo'}/{name}`)
        if found is Zone:
            zones.set(name, found)
        else:
            return None
    return zones.get(name, fixed_zone(0))

# The name becomes part of a path, and can come from anybody.
pure fn is_zone_name(name: string) -> bool:
    for symbol in name:
        let is_known = is_letter(symbol) or c'0' <= symbol <= c'9' or symbol in [c'/', c'_', c'-', c'+']
        if not is_known:
            return false
    return name != '' and not name.starts_with('/')

fn zone_of_file(path: string) -> Option[Zone]:
    return read_zone(zone_file(path))

# A TZif file (RFC 8536): a block with 32 bits for each moment, and from version 2 on another one with 64 bits, and a
# rule for the years after it.
pure fn read_zone(data: list[byte]) -> Option[Zone]:
    let first = Block(data, 0, 4)
    if not first.is_valid():
        return None
    if data.get(4) == byte(0):
        return first.zone(None)
    let second = Block(data, first.end(), 8)
    if not second.is_valid():
        return None
    let rule: list[byte] = []
    for at in (second.end() + 1)..data.len():
        if data.get(at) == b'\n':
            break
        rule.append(data.get(at))
    return second.zone(rule_of(rule))

class Block:
    data: list[byte]
    start: int64
    size: int64

    fn new(data: list[byte], start: int64, size: int64):
        self.data = data
        self.start = start
        self.size = size

    fn number(self, at: int64, size: int64) -> int64:
        let found = int64(self.data.get(at)) < 128 ? int64(0) : int64(-1)
        for next in at..at + size:
            found := (found << 8) | int64(self.data.get(next))
        return found

    # The header has, from byte 20 on, how many of these there are: marks for UTC, marks for standard time, leap
    # seconds, changes, kinds of time, and letters of their names.
    fn count(self, place: int64) -> int64:
        return self.number(self.start + 20 + 4 * place, 4)

    fn end(self) -> int64:
        let times = self.count(3) * (self.size + 1) + self.count(4) * 6
        let others = self.count(5) + self.count(2) * (self.size + 4) + self.count(1) + self.count(0)
        return self.start + 44 + times + others

    fn is_valid(self) -> bool:
        if self.start + 44 > self.data.len():
            return false
        for index, symbol in [b'T', b'Z', b'i', b'f']:
            if self.data.get(self.start + index) != symbol:
                return false
        for place in 0..6:
            if self.count(int64(place)) < 0:
                return false
        if self.count(4) == 0 or self.end() > self.data.len():
            return false
        # Nobody's clock is more than 26 hours from UTC. A larger number would leave the calendar.
        let kinds = self.start + 44 + self.count(3) * (self.size + 1)
        for index in int64(0)..self.count(4):
            if abs(self.number(kinds + 6 * index, 4)) > 26 * HOUR:
                return false
        for index in int64(0)..self.count(3):
            if int64(self.data.get(self.start + 44 + self.count(3) * self.size + index)) >= self.count(4):
                return false
        return true

    fn zone(self, rule: Option[Rule]) -> Zone:
        let count = self.count(3)
        let kinds = self.start + 44 + count * self.size
        let changes: list[int64] = []
        let offsets = [self.number(kinds + count, 4)]
        for index in int64(0)..count:
            changes.append(self.number(self.start + 44 + index * self.size, self.size))
            offsets.append(self.number(kinds + count + 6 * int64(self.data.get(kinds + index)), 4))
        return Zone(changes, offsets, rule)

# When a clock changes every year. `kind` is `M` for a day of the week in a month, `J` for a day of the year that does
# not count February 29, and `0` for one that does.
record Change:
    kind: byte
    month: int64
    week: int64
    day: int64
    time: int64

class Rule:
    standard: int64
    summer: int64
    start: Change
    end: Change

    fn new(standard: int64, summer: int64, start: Change, end: Change):
        self.standard = standard
        self.summer = summer
        self.start = start
        self.end = end

    fn offset(self, moment: int64) -> int64:
        if self.summer == self.standard:
            return self.standard
        let year = civil((moment + self.standard) // DAY).year
        let start = clock_of(self.start, year) - self.standard
        let end = clock_of(self.end, year) - self.summer
        let is_summer = start < end ? start <= moment < end : not (end <= moment < start)
        return is_summer ? self.summer : self.standard

pure fn clock_of(change: Change, year: int64) -> int64:
    let first = days_to(year, 1, 1)
    if change.kind == b'J':
        let is_later = change.day >= 60 and month_length(year, 2) == 29
        return (first + (is_later ? change.day : change.day - 1)) * DAY + change.time
    if change.kind == b'0':
        return (first + change.day) * DAY + change.time
    # Week 5 is the last one with this day. Sunday is 0.
    let start = days_to(year, change.month, 1)
    let day = (change.day - weekday_of(start)) % 7 + 7 * (change.week - 1)
    return (start + (day < month_length(year, change.month) ? day : day - 7)) * DAY + change.time

# The rule of a TZ variable, such as `<-03>3` or `EST5EDT,M3.2.0,M11.1.0`. Its offsets count to the west.
pure fn rule_of(data: list[byte]) -> Option[Rule]:
    let reader = RuleReader(data)
    reader.skip(b':')
    reader.name()
    let standard = -reader.time()
    let never = Change { kind: b'M', month: 1, week: 1, day: 0, time: 0 }
    let start = never
    let end = never
    let summer = standard
    if reader.next() != byte(0):
        reader.name()
        summer := standard + HOUR
        if reader.next() != b',':
            summer := -reader.time()
        start := reader.change()
        end := reader.change()
    if reader.is_wrong or reader.next() != byte(0):
        return None
    return Rule(standard, summer, start, end)

class RuleReader:
    data: list[byte]
    at: int64 = 0
    is_wrong: bool = false

    fn new(data: list[byte]):
        self.data = data

    # 0 at the end, and after something wrong
    fn next(self) -> byte:
        return self.is_wrong or self.at >= self.data.len() ? byte(0) : self.data.get(self.at)

    fn skip(self, symbol: byte) -> bool:
        let found = self.next() == symbol
        if found:
            self.at += 1
        return found

    fn need(self, is_there: bool) -> None:
        if not is_there:
            self.is_wrong := true

    fn name(self) -> None:
        let start = self.at
        if self.skip(b'<'):
            loop self.next() != b'>' and self.next() != byte(0):
                self.at += 1
            self.need(self.skip(b'>'))
        else:
            loop b'A' <= self.next() <= b'Z' or b'a' <= self.next() <= b'z':
                self.at += 1
        self.need(self.at - start >= 3)

    fn number(self, most: int64) -> int64:
        let start = self.at
        let total: int64 = 0
        loop b'0' <= self.next() <= b'9' and self.at - start < 3:
            total := total * 10 + int64(self.next()) - 48
            self.at += 1
        self.need(self.at > start and total <= most)
        return total

    fn time(self) -> int64:
        let is_negative = self.skip(b'-')
        if not is_negative:
            self.skip(b'+')
        let hours = self.number(167)
        let minutes = self.skip(b':') ? self.number(59) : 0
        let seconds = self.skip(b':') ? self.number(59) : 0
        let size = clock_seconds(hours, minutes, seconds)
        return is_negative ? -size : size

    fn change(self) -> Change:
        self.need(self.skip(b','))
        let month: int64 = 1
        let week: int64 = 1
        let kind = self.next() == b'M' or self.next() == b'J' ? self.next() : b'0'
        if self.skip(b'M'):
            month := self.number(12)
            self.need(month > 0 and self.skip(b'.'))
            week := self.number(5)
            self.need(week > 0 and self.skip(b'.'))
        else:
            self.skip(b'J')
        let day = self.number(kind == b'M' ? 6 : 365)
        self.need(kind != b'J' or day > 0)
        let time = self.skip(b'/') ? self.time() : 2 * HOUR
        return Change { kind: kind, month: max(month, int64(1)), week: week, day: day, time: time }
