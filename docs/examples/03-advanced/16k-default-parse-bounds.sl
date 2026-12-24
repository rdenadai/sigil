# The values that a type creates: `default`, `parse`, `lowest`, and `highest`.

type Port = int32 where value > 0

# A field without a default of its own gets that of its type.
@derive(Default)
record Settings:
    host: string = 'localhost'
    retries: int32
    tags: list[string]

@derive(Default)
class Report:
    pub settings: Settings
    pub lines: list[string]
    pub width: int32 = 80

class Money:
    pub cents: int64

    pub fn new(cents: int64):
        self.cents = cents

    pub static fn default() -> Self:
        return Money(0)

    pub static fn parse(text: string) -> Result[Self, string]:
        return Ok(Money(try int64.parse(text)))

    pub fn add(self, other: Self) -> Self:
        return Money(self.cents + other.cents)

fn sum[T: Addable & Default](values: list[T]) -> T:
    let total = T.default()
    for value in values:
        total += value
    return total

fn largest[T: Comparable & Bounded](values: list[T]) -> T:
    let best = T.lowest()
    for value in values:
        best := max(best, value)
    return best

# The type argument says what the words become.
fn read[T: Parsable](words: list[string]) -> Result[list[T], string]:
    let values: list[T] = []
    for word in words:
        values.append(try T.parse(word))
    return Ok(values)

fn main() -> None:
    print(sum([1, 2, 3]))
    print(sum[float64]([]))
    print(sum([Money(2), Money(3)]).cents)
    print(largest([3, 9, 4]))
    print(largest[float64]([]))

    print(read[int32](['4', '5']))
    print(read[bool](['true', 'yes']))
    match read[Money](['250']):
        Ok(prices) => print(prices.get(0).cents)
        Err(problem) => print(problem)

    # A type that the program names has the methods too.
    print(Port.parse('8080'))
    print(Port.parse('0'))
    print(byte.highest())
    print(Settings.default())
    let report = Report.default()
    report.lines.append('first')
    print(report.lines)
    print(report.width)
    print(Report.default().lines)
