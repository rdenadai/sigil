from codegen_errors import CodegenError

const VALUE_OPTIONS = ['--build-dir', '--link-lib', '--link-search', '--link-arg', '--emit', '--format', '--filter', '--cases', '--seed', '--max-shrinks', '--jobs', '--profile', '--cov-report', '--cov-fail-under', '--cov-branch-fail-under', '--sanitize', '--path', '--git', '--registry', '--tag', '--rev', '--version', '--folder', '--target', '--index', '--yank', '--unyank', '--verify']

# A separate option cannot serve as another option's value. Use --flag=-value
# to pass literal switches. Negative numbers, a lone dash and text with a space are values.
export fn separate_value(text: string) -> bool:
    if not text.starts_with('-') or text == '-':
        return true
    if text.contains(' '):
        # `--known=a b` is still the option.
        let equals = text.find('=')
        let flag = equals is int64 ? text.slice(0, equals) : ''
        return flag not in VALUE_OPTIONS
    let point = false
    for letter in text.slice(1, text.len()):
        if letter == c'.' and not point and not text.ends_with('.'):
            point := true
        else if letter < c'0' or letter > c'9':
            return false
    return true

# Keep the seed as a string. It can use the full unsigned 64-bit range.
fn normalize_number(raw: string, maximum: string) -> Option[string]:
    let text = raw.trim()
    let negative = text.starts_with('-')
    if negative or text.starts_with('+'):
        text := text.slice(1, text.len())
    if text == '' or text.starts_with('_') or text.ends_with('_') or text.contains('__'):
        return None
    text := text.replace('_', '')
    let index: int64 = 0
    let leading = true
    for letter in text:
        if letter < c'0' or letter > c'9':
            return None
        if leading and letter == c'0' and index + 1 < text.len():
            index += 1
        else:
            leading := false
    let value = text.slice(index, text.len())
    if negative and value != '0':
        return None
    if value.len() > maximum.len() or (value.len() == maximum.len() and value > maximum):
        return None
    return value

export fn property_number(flag: string, text: string) -> Result[string, CodegenError]:
    let maximum = flag == '--seed' ? '18446744073709551615' : '1000000000'
    let value = normalize_number(text, maximum)
    let minimum = flag == '--cases' ? '1' : '0'
    if value is not string or (flag == '--cases' and value == '0'):
        return Err(CodegenError { message: `argument {flag}: expected a whole number from {minimum} to {maximum}, got '{text}'` })
    return Ok(value)
