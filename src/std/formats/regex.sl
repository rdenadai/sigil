module std.formats.regex

# A mistake in a pattern. `position` counts characters from 0.
export record RegexError:
    message: string
    position: int64

# For a pattern in the program. A mistake in a literal is an error of the compiler, and any other one ends the program.
export pure fn compile(pattern: string) -> Regex:
    return Regex(compile_program(pattern))

# For a pattern that comes from outside of the program
export pure fn parse(pattern: string) -> Result[Regex, RegexError]:
    return match parse_program(pattern):
        Ok(program) => Ok(Regex(program))
        Err(error) => Err(error)

# No method changes it. The program is a list of numbers that src/runtime/regex/ reads.
export class Regex:
    program: list[int32]

    fn new(program: list[int32]):
        self.program = program

    # Whether the pattern is somewhere in the text
    pub pure fn match(self, text: string) -> bool:
        return matches(self.program, text)

    pub pure fn find(self, text: string) -> Option[Match]:
        let found = places(self.program, text, 1)
        return found.len() == 0 ? None : Match(self.program, text, found, 0)

    pub pure fn find_all(self, text: string) -> list[Match]:
        let stride = width(self.program)
        let made: list[Match] = []
        for block in match_blocks(self.program, text, stride):
            for index in 0..block.len() // stride:
                made.append(Match(self.program, text, block, index * stride))
        return made

    # In the replacement, `$1` and `${year}` are groups, and `$$` is a `$`.
    pub pure fn replace(self, text: string, replacement: string) -> string:
        return replaced(self.program, text, replacement)

    pub pure fn split(self, text: string) -> list[string]:
        let found = places(self.program, text, int64.highest())
        let parts: list[string] = []
        let start: int64 = 0
        let at: int64 = 0
        loop at < found.len():
            parts.append(part(text, start, found.get(at + 2)))
            start := found.get(at + 3)
            at += width(self.program)
        parts.append(part(text, start, -1))
        return parts

# The original table belongs to this call. Match values keep only their own blocks.
pure fn match_blocks(program: list[int32], text: string, stride: int64) -> list[list[int64]]:
    return blocks(places(program, text, int64.highest()), stride)

# How many numbers `places` gives for each match: its start and its end in characters, and then in bytes the start and
# the end of the match and of each group.
pure fn width(program: list[int32]) -> int64:
    return program.get(0) + 2

# One place where a pattern is in a text
export class Match:
    program: list[int32]
    source: string
    # The offsets for this block of matches. The ones for this match start at `first`.
    places: list[int64]
    first: int64

    fn new(program: list[int32], source: string, places: list[int64], first: int64):
        self.program = program
        self.source = source
        self.places = places
        self.first = first

    pub pure fn text(self) -> string:
        return part(self.source, self.places.get(self.first + 2), self.places.get(self.first + 3))

    # In characters, as `slice` counts them
    pub pure fn start(self) -> int64:
        return self.places.get(self.first)

    pub pure fn end(self) -> int64:
        return self.places.get(self.first + 1)

    # A group by its number or its name, and None when it took no part. The number 0 is the whole match.
    pub pure fn get(self, group: Union[int64, string]) -> Option[string]:
        return self.group(group is string ? group_named(self.program, group) : group_numbered(self.program, group))

    # All groups from 1 on
    pub pure fn groups(self) -> list[Option[string]]:
        let found: list[Option[string]] = []
        for number in 1..width(self.program) // 2 - 1:
            found.append(self.group(number))
        return found

    pure fn group(self, number: int64) -> Option[string]:
        let start = self.places.get(self.first + 2 * number + 2)
        return start < 0 ? None : part(self.source, start, self.places.get(self.first + 2 * number + 3))
