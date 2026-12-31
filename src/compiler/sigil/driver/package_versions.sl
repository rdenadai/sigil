# Compare decimal components by length and then spelling, without an integer size limit.
fn components(text: string, exact: bool) -> Option[list[string]]:
    let parts = text.split('.')
    if parts.len() > 3 or (exact and parts.len() != 3):
        return None
    for part in parts:
        if part == '' or (part.len() > 1 and part.starts_with('0')):
            return None
        for letter in part:
            if letter < c'0' or letter > c'9':
                return None
    return parts

export fn release_version(text: string) -> bool:
    return components(text, true) is not None

fn comparator(clause: string) -> string:
    for operator in ['>=', '<=', '>', '<', '=', '^', '~']:
        if clause.starts_with(operator):
            return operator
    return ''

export fn valid_version_range(text: string) -> bool:
    if text.trim() == '*':
        return true
    for raw in text.split(','):
        let clause = raw.trim()
        let operator = comparator(clause)
        if components(clause.slice(operator.len(), clause.len()).trim(), false) is None:
            return false
    return true

fn compare(version: list[string], bound: list[string], count: int64) -> int32:
    for index in 0..count:
        let actual = version.get(index)
        let expected = bound.get(index, '0')
        if actual.len() != expected.len():
            return actual.len() < expected.len() ? -1 : 1
        if actual != expected:
            return actual < expected ? -1 : 1
    return 0

export fn release_after(text: string, earlier: string) -> bool:
    let left = components(text, true)
    if left is not list[string]:
        return false
    let right = components(earlier, true)
    return right is not list[string] or compare(left, right, 3) > 0

fn bound_matches(version: list[string], bound: list[string], operator: string) -> bool:
    let order = compare(version, bound, 3)
    if operator == '>=':
        return order >= 0
    if operator == '<':
        return order < 0
    if operator == '>' or operator == '<=':
        let prefix_order = compare(version, bound, bound.len())
        return operator == '>' ? prefix_order > 0 : prefix_order <= 0
    if order < 0:
        return false
    let prefix = bound.len()
    if operator == '~':
        prefix := min(prefix, 2)
    else if operator == '^':
        for index in 0..bound.len():
            if bound.get(index) != '0':
                prefix := index + 1
                break
    return compare(version, bound, prefix) == 0

export fn version_matches(text: string, range_text: string) -> bool:
    let version = components(text, true)
    if version is not list[string]:
        return false
    if range_text.trim() == '*':
        return true
    for raw in range_text.split(','):
        let clause = raw.trim()
        let operator = comparator(clause)
        let bound = components(clause.slice(operator.len(), clause.len()).trim(), false)
        if bound is not list[string] or not bound_matches(version, bound, operator):
            return false
    return true
