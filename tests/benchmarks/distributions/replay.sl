# Run the calls of a vector file, from standard input, and write each line with what it gives now. A line that is
# not a `case` or a `call` is a comment and is written as it is. tests/e2e/test_distribution_vectors.py compares the
# output with the file, so this program never writes an expected value by itself.
#
#   case NAME seed=N [script=HEX,HEX]     a new stream; the scripted words come before those of the seed
#   call METHOD ARG... -> RESULT          floats are the 16 hex digits of their bits, `binomial` takes trials first
#   call float -> RESULT                  the old calls of Rng, on the same stream
#   call int_between LOW HIGH -> RESULT
#   alias METHOD ARG... -> RESULT         a call through a second name of the same stream

from dispatch import Value, call
from errors import DistributionError
from stream import Stream, seeded

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

fn digits_of() -> list[string]:
    return '0 1 2 3 4 5 6 7 8 9 a b c d e f'.split(' ')

fn hex(value: int64) -> string:
    let digits = digits_of()
    let text: list[string] = []
    for place in int64(0)..16:
        text.append(digits.get((value >> (60 - 4 * place)) & 15))
    return ''.join(text)

fn unhex(text: string) -> int64:
    let digits = digits_of()
    let value: int64 = 0
    for letter in text:
        value := value << 4
        for place in int64(0)..16:
            if digits.get(place) == string(letter):
                value := value | place
    return value

# The bits of a float64 and back, through eight bytes of C memory
fn bits_of(value: float64) -> int64:
    let bits: int64 = 0
    unsafe:
        let memory = calloc(1, 8)
        ptr[float64](memory).write(value)
        bits := ptr[int64](memory).read()
        free(memory)
    return bits

fn number_of(bits: int64) -> float64:
    let value: float64 = 0.0
    unsafe:
        let memory = calloc(1, 8)
        ptr[int64](memory).write(bits)
        value := ptr[float64](memory).read()
        free(memory)
    return value

fn outcome(stream: Stream, method: string, arguments: list[string]) -> string:
    if method == 'float':
        return `ok f:{hex(bits_of(stream.float()))}`
    if method == 'int_between':
        return `ok i:{stream.int_between(int64(arguments.get(0)), int64(arguments.get(1)))}`
    let trials: int64 = 0
    let first: int64 = 0
    if method == 'binomial':
        trials := int64(arguments.get(0))
        first := 1
    let reals: list[float64] = []
    for place in first..arguments.len():
        reals.append(number_of(unhex(arguments.get(place))))
    return match call(stream, method, reals, trials):
        Ok(value) => value_text(value)
        Err(error) => error_text(error)

fn value_text(value: Value) -> string:
    if value.whole:
        return `ok i:{value.integer}`
    return `ok f:{hex(bits_of(value.real))}`

fn error_text(error: DistributionError) -> string:
    let parameter = error.parameter ?? '-'
    return `err {error.reason} {error.method} {parameter}`

fn joined(items: list[string]) -> string:
    if items.len() == 0:
        return '-'
    return ','.join(items)

fn record_of(stream: Stream, input: string) -> string:
    let parts = input.split(' ')
    let arguments: list[string] = []
    for place in int64(2)..parts.len():
        arguments.append(parts.get(place))
    stream.reset()
    let result = outcome(stream, parts.get(1), arguments)
    let words: list[string] = []
    for word in stream.words:
        words.append(hex(word))
    let taken = `draws={stream.count} words={joined(words)} path={joined(stream.trace)}`
    return `{input} -> {result} {taken} next={hex(stream.peek())}`

fn stream_of(line: string) -> Stream:
    let seed: int64 = 0
    let script: list[int64] = []
    for part in line.split(' '):
        if part.starts_with('seed='):
            seed := int64(part.split('=').get(1))
        if part.starts_with('script='):
            for word in part.split('=').get(1).split(','):
                script.append(unhex(word))
    let stream = seeded(seed, script)
    stream.tracing := true
    return stream

fn main() -> None:
    let stream = seeded(0)
    loop:
        let line = input()
        if line == '':
            break
        if line.starts_with('case '):
            stream := stream_of(line)
            print(line)
        else if line.starts_with('call ') or line.starts_with('alias '):
            let other = stream
            let target = stream
            if line.starts_with('alias '):
                target := other
            print(record_of(target, line.split(' -> ').get(0)))
        else:
            print(line)
