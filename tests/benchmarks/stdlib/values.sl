# Regular expressions, URLs and dates. Arguments: operation, count.

import std.system.env as env
import std.chrono.date as date
import std.formats.regex as regex
import std.formats.url as url
from std.chrono.date import Date, TimeUnit
from std.formats.url import Url
from std.formats.regex import Regex

class Inputs:
    pub texts: list[string]
    pub pattern: Regex = regex.compile(r'(\d{4})-(\d\d)-(\d\d)')
    pub comma: Regex = regex.compile(r'\s*[,;]\s*')
    pub urls: list[Url] = []
    pub dates: list[Date] = []

    fn new(self, texts: list[string]):
        self.texts = texts

fn texts_of(operation: string) -> list[string]:
    if operation == 'regex_compile':
        return [r'(\d{4})-(\d\d)-(\d\d)', r'\s*[,;]\s*', r'[a-z_]+@[a-z]+\.[a-z]{2,}', r'(?:ab|cd)*e+?f']
    if operation == 'regex_malformed':
        return ['(a', 'a{2,1}', '[z-a]', r'(a)\1', '*a']
    if operation.starts_with('regex'):
        return [
            'due 2026-12-25, paid 2026-12-30; late',
            'maçã , pêra;uva,  figo ; 1999-01-02',
            'nothing to find in this line at all'
        ]
    if operation == 'url_codec':
        return ['a/b é', 'Ana & Bia=ok?', 'plain-text_1.0~', '100% 🦊 #frag+']
    if operation == 'url_malformed':
        return ['example.com', 'http://', 'http://a b/', 'http://host:99999/', 'http://host/%zz']
    if operation.starts_with('url'):
        return [
            'https://example.com/search?tag=sigil&tag=new&q=a%20b#top',
            'http://ana@host.test:8080/a/b%2Fc/d',
            'https://example.com/'
        ]
    if operation == 'date_malformed':
        return ['2026-02-30T00:00:00Z', '2026-13-01T00:00:00Z', 'yesterday', '2026-01-01T25:00:00Z', '']
    return ['2026-01-31T23:59:59Z', '2024-02-28T12:00:00Z', '1999-12-31T00:00:01Z', '2000-03-01T06:30:00Z']

fn prepared(operation: string) -> Result[Inputs, Error]:
    let inputs = Inputs(texts_of(operation))
    if operation == 'url_write' or operation == 'url_join':
        for text in inputs.texts:
            inputs.urls.append(try url.parse(text))
    if operation == 'date_format' or operation == 'date_math':
        for text in inputs.texts:
            inputs.dates.append(try date.parse(text))
    return Ok(inputs)

fn emit(text: string, show: bool) -> int64:
    if show:
        print(`[{text}]`)
    return int64(len(text))

fn regex_step(operation: string, inputs: Inputs, i: int64, show: bool) -> Result[int64, Error]:
    let text = inputs.texts.get(i)
    if operation == 'regex_compile':
        let made = try regex.parse(text)
        if show:
            print(made.match('ab@cd.ef 2026-12-25, ef'))
        return Ok(1)
    if operation == 'regex_malformed':
        let found = match regex.parse(text):
            Ok(_) => emit('accepted', show)
            Err(_) => emit('rejected', show)
        return Ok(found)
    if operation == 'regex_find':
        let found = inputs.pattern.find_all(text)
        if show:
            for one in found:
                print(`{one.start()} {one.end()} {one.text()} {one.get(2) ?? '-'}`)
        return Ok(int64(len(found)))
    if operation == 'regex_replace':
        return Ok(emit(inputs.pattern.replace(text, '$3/$2/$1'), show))
    let found = inputs.comma.split(text)
    if show:
        print('/'.join(found))
    return Ok(int64(len(found)))

fn url_step(operation: string, inputs: Inputs, i: int64, show: bool) -> Result[int64, Error]:
    let text = inputs.texts.get(i)
    if operation == 'url_parse':
        let found = try url.parse(text)
        if show:
            print(`{found.scheme} {found.user} {found.host} {found.port} {found.path} {found.fragment}`)
            for name in ['tag', 'q']:
                print(`{name}={','.join(found.query.get_all(name))}`)
        return Ok(int64(len(found.path)))
    if operation == 'url_write':
        return Ok(emit(inputs.urls.get(i).to_string(), show))
    if operation == 'url_join':
        return Ok(emit((try inputs.urls.get(i).join('../help?page=2')).to_string(), show))
    if operation == 'url_codec':
        let encoded = url.encode(text)
        let decoded = try url.decode(encoded)
        if show:
            print(`{encoded} {decoded}`)
        return Ok(int64(len(encoded) + len(decoded)))
    let found = match url.parse(text):
        Ok(_) => emit('accepted', show)
        Err(_) => emit('rejected', show)
    return Ok(found)

fn date_step(operation: string, inputs: Inputs, i: int64, show: bool) -> Result[int64, Error]:
    if operation == 'date_parse':
        let found = try date.parse(inputs.texts.get(i))
        if show:
            print(`{found.year()} {found.month()} {found.day()} {found.hour()} {found.minute()} {found.second()}`)
        return Ok(found.day() + found.second())
    if operation == 'date_format':
        return Ok(emit(inputs.dates.get(i).format('DD/MM/YYYY HH:mm:ss'), show))
    if operation == 'date_math':
        let start = inputs.dates.get(i)
        let later = start.add(45, TimeUnit.Day)
        if show:
            print(`{later.format('YYYY-MM-DD')} {later.weekday()} {later.diff(start, TimeUnit.Hour)}`)
        return Ok(later.day())
    let found = match date.parse(inputs.texts.get(i)):
        Ok(_) => emit('accepted', show)
        Err(_) => emit('rejected', show)
    return Ok(found)

fn step(operation: string, inputs: Inputs, i: int64, show: bool) -> Result[int64, Error]:
    if operation.starts_with('regex'):
        return regex_step(operation, inputs, i, show)
    if operation.starts_with('url'):
        return url_step(operation, inputs, i, show)
    return date_step(operation, inputs, i, show)

fn main() -> Result[None, Error]:
    let args = env.args()
    let operation = args.get(0)
    let count = int64(args.get(1))
    let inputs = try prepared(operation)
    let size = int64(len(inputs.texts))
    let total: int64 = 0
    for i in 0..count:
        total += try step(operation, inputs, i % size, false)
    for i in 0..size:
        try step(operation, inputs, i, true)
    print(total)
    return Ok(None)
