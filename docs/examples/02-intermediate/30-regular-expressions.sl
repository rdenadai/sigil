# Patterns: is a text of this form, where are its parts, and what comes in their place

import std.formats.regex as regex
from std.formats.regex import Match, Regex, RegexError

# In r'...' a \ is a plain character. The compiler checks the pattern, and the program compiles it once.
const DAY = regex.compile(r'(?<year>\d{4})-(\d\d)-(\d\d)')
const SETTING = regex.compile(r'(?m)^\s*(\w+)\s*=\s*(.*?)\s*$')

# `match` is a reserved word, and the name of a method as well.
class Route:
    pattern: Regex

    fn new(pattern: Regex):
        self.pattern = pattern

    pub fn match(self, path: string) -> Option[string]:
        return self.pattern.find(path)?.get('id')

# A pattern that a person writes can be wrong, so `parse` gives a Result.
fn count(pattern: string, text: string) -> Result[int64, RegexError]:
    let found = try regex.parse(pattern)
    return Ok(found.find_all(text).len())

fn main() -> Result[None, Error]:
    print(DAY.match('due 2026-12-25'))
    let found = DAY.find('due 2026-12-25')
    if found is Match:
        print(`{found.text()} at {found.start()} to {found.end()}`)
        print(found.get('year'))
        print(found.get(2))
        print(found.groups())
    print(DAY.replace('due 2026-12-25', '$3/$2/$1'))
    print(regex.compile(r'\s*,\s*').split('a , b,c'))

    for setting in SETTING.find_all('  name = sigil \n# none\nsize=10'):
        print(`{setting.get(1) ?? ''}: {setting.get(2) ?? ''}`)

    # A word can have the letters and the accents of any language.
    for word in regex.compile(r'(?i)\bÁ\w*').find_all('Água, área e casa'):
        print(`{word.text()} {word.start()}`)

    let user = Route(regex.compile(r'^/users/(?<id>\d+)$'))
    print(user.match('/users/42') ?? 'no user')
    print(user.match('/users/ana') ?? 'no user')

    print(try count('[aeiou]', 'regular expression'))
    match count('(a+', 'aaa'):
        Ok(places) => print(places)
        Err(error) => print(`position {error.position}: {error.message}`)

    # The time grows with the length of the text, for every pattern.
    print(regex.compile('(a+)+b').match('a'.repeat(100000)))
    return Ok(None)
