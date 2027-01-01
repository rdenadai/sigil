# The values of the coverage options and settings.

# A minimum as an exact fraction, so that the counts are compared before any rounding.
export record Percent:
    numerator: int64
    scale: int64
    text: string

export fn reaches(minimum: Percent, covered: int64, total: int64) -> bool:
    return total > 0 and covered * 100 * minimum.scale >= minimum.numerator * total

fn digits(text: string) -> bool:
    for letter in text:
        if letter < c'0' or letter > c'9':
            return false
    return true

export fn read_percent(text: string) -> Option[Percent]:
    let parts = text.split('.')
    if parts.len() > 2 or text == '':
        return None
    let whole = parts.get(0)
    let fraction = parts.len() == 2 ? parts.get(1) : ''
    if whole == '' or whole.len() > 3 or fraction.len() > 9 or not digits(whole) or not digits(fraction):
        return None
    if parts.len() == 2 and fraction == '':
        return None
    let scale: int64 = 1
    for letter in fraction:
        scale *= 10
    let numerator = int64(`{whole}{fraction}`)
    if numerator > 100 * scale:
        return None
    return Percent { numerator: numerator, scale: scale, text: text }

export fn report_format(text: string) -> Option[string]:
    let colon = text.find(':')
    let format = colon is int64 ? text.slice(0, colon) : text
    let found: Option[string] = None
    if format in ['term', 'term-missing']:
        if colon is not int64:
            found := format
        return found
    if format in ['html', 'json', 'lcov'] and not (colon is int64 and colon + 1 == text.len()):
        found := format
    return found
