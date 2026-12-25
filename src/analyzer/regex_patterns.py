"""Check a pattern of std.formats.regex that stands in the source, without the runtime.

The rules, the messages, and the positions are those of src/runtime/regex/parse.c, which reads a pattern when the
program runs. Only the runtime makes a program of it, so this file counts the steps and keeps nothing else.
"""

from __future__ import annotations

import re

_MOST_STEPS = 10_000
_MOST_GROUPS = 100
_DEEPEST = 100
_COUNT = re.compile(r"\*|\+|\?|\{([0-9]*)(?:(,)([0-9]*))?\}")
_NAME = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)>")
_SCALAR = re.compile(r"\{([0-9A-Fa-f]{1,6})\}")
_CATEGORY = re.compile(r"\{(L[ultmo]?|M[nce]?|N[dlo]?|P[cdseifo]?|S[mcko]?|Z[slp]?|C[cfson]?)\}")
_SWITCHES = re.compile(r"\(\?[ims]")
_ESCAPED = {"n": "\n", "r": "\r", "t": "\t", "0": "\0"}


class PatternError(Exception):
    """A mistake in a pattern. ``position`` counts characters from 0."""

    def __init__(self, message: str, position: int) -> None:
        super().__init__(message)
        self.message = message
        self.position = position


class _Pattern:
    def __init__(self, text: str) -> None:
        self.text = text
        self.at = 0
        self.groups = 0
        self.depth = 0
        self.names: set[str] = set()

    def peek(self) -> str:
        return self.text[self.at : self.at + 1]

    def take(self) -> str:
        self.at += 1
        return self.text[self.at - 1 : self.at]

    def accept(self, character: str) -> bool:
        if not self.text.startswith(character, self.at):
            return False
        self.at += len(character)
        return True

    def accept_match(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        if (found := pattern.match(self.text, self.at)) is not None:
            self.at = found.end()
        return found

    def check(self) -> None:
        self.switches()
        steps = self.choice()
        if self.peek():
            raise PatternError("this ')' has no '('", self.at)
        if steps > _MOST_STEPS:
            raise PatternError("the pattern has more than 10,000 steps when each {...} is written out", 0)

    def switches(self) -> None:
        while _SWITCHES.match(self.text, self.at):
            start = self.at
            self.at += 2
            while not self.accept(")"):
                if self.take() not in {"i", "m", "s"}:
                    raise PatternError("expected switches for the whole pattern, such as (?i) or (?ims)", start)

    # Each of these returns the number of steps, as the tree of parse.c has them.

    def choice(self) -> int:
        steps = self.sequence()
        while self.accept("|"):
            steps += self.sequence() + 2
        return steps

    def sequence(self) -> int:
        steps = 0
        while self.peek() not in {"", "|", ")"}:
            steps += self.repeat()
        return min(steps, _MOST_STEPS + 1)

    def repeat(self) -> int:
        start = self.at
        if self.count() is not None:
            raise PatternError("there is nothing to repeat before this", start)
        is_place = self.peek() in {"^", "$"} or self.text[self.at : self.at + 2] in {r"\b", r"\B"}
        steps = self.part()
        start = self.at
        if (count := self.count()) is None:
            return steps
        if is_place:
            raise PatternError("there is nothing to repeat before this", start)
        self.accept("?")
        start = self.at
        if self.count() is not None:
            raise PatternError("this repeats a repeat: write (?:...) around the first one", start)
        low, high = count
        if steps == 0:
            return 0
        if high is None:
            steps = steps * low + 1 if low else steps + 2
        else:
            steps = steps * low + (steps + 1) * (high - low)
        return min(steps, _MOST_STEPS + 1)

    def count(self) -> tuple[int, int | None] | None:
        start = self.at
        found = self.accept_match(_COUNT)
        if found is None:
            return None
        if not found[0].startswith("{"):
            return (1 if found[0] == "+" else 0), (1 if found[0] == "?" else None)
        low, comma, high = found.groups()
        if not low and not high:
            self.at = start
            return None
        if not low:
            raise PatternError("write {0,5} for up to five times", start)
        # Shorter texts, because int() refuses very long ones.
        least = min(int(low.lstrip("0")[:7] or 0), 1_000_000)
        most = min(int(high.lstrip("0")[:7] or 0), 1_000_000) if high else None if comma else least
        if most is not None and most < least:
            raise PatternError("the first number of this {...} is larger than the second", start)
        return least, most

    def part(self) -> int:
        start = self.at
        character = self.take()
        if character == "(":
            return self.group(start)
        if character == "[":
            self.character_class(start)
        elif character == "\\":
            letter = self.take()
            if letter not in {"b", "B"}:
                if letter and letter in "123456789k":
                    raise PatternError("a pattern cannot go back to a group, because that can take forever", start)
                if not self.named_class(letter, start):
                    self.escaped(letter, start)
        return 1

    def group(self, start: int) -> int:
        is_group = not self.accept("?:")
        name = None
        if is_group and self.accept("?"):
            if any(self.accept(sign) for sign in ("=", "!", "<=", "<!")):
                raise PatternError("a pattern cannot look around, because that can take forever", start)
            if self.accept("P"):
                raise PatternError("a group with a name is written (?<name>...)", start)
            if not self.accept("<"):
                raise PatternError(
                    "expected (...), (?:...), or (?<name>...); the switches (?i), (?m), and (?s) stand at the start",
                    start,
                )
            name = self.accept_match(_NAME)
            if name is None:
                raise PatternError("expected a name of letters, digits, and '_', and a '>'", start)
            if name[1] in self.names:
                raise PatternError("another group has this name", start)
            self.names.add(name[1])
        self.groups += is_group
        if self.groups > _MOST_GROUPS:
            raise PatternError("a pattern has at most 100 groups", start)
        self.depth += 1
        if self.depth > _DEEPEST:
            raise PatternError("the groups are more than 100 deep", start)
        steps = self.choice()
        self.depth -= 1
        if not self.accept(")"):
            raise PatternError("expected a ')' for this '('", start)
        return steps + 2 * is_group

    def named_class(self, letter: str, start: int) -> bool:
        """Whether `\\` and this letter are a class, such as `\\d`."""
        if letter in {"p", "P"} and self.accept_match(_CATEGORY) is None:
            raise PatternError("expected a general category of Unicode, such as \\p{L}, \\p{Lu}, or \\p{Nd}", start)
        return letter in {"d", "D", "w", "W", "s", "S", "p", "P"}

    def escaped(self, letter: str, start: int) -> str:
        """The character that `\\` and this letter mean, outside and inside of `[...]`."""
        if letter in _ESCAPED:
            return _ESCAPED[letter]
        if letter == "u":
            if (digits := self.accept_match(_SCALAR)) is None:
                raise PatternError("expected one to six digits and a '}', such as \\u{e9}", start)
            scalar = int(digits[1], 16)
            if scalar > 0x10FFFF or 0xD800 <= scalar <= 0xDFFF:
                raise PatternError("there is no character with this number", start)
            return chr(scalar)
        if not letter:
            raise PatternError("expected a character after the \\", start)
        if letter.isascii() and not letter.isalnum():
            return letter
        raise PatternError("this \\ has no meaning here: write \\\\ for the character itself", start)

    def class_item(self) -> str | None:
        """One character of `[...]`, or None after a class of its own, such as `\\d`."""
        start = self.at
        character = self.take()
        if character == "[" and self.peek() == ":":
            raise PatternError("a class such as [:alpha:] is written \\p{L} here; write \\[ for the character", start)
        if character != "\\":
            return character
        letter = self.take()
        return None if self.named_class(letter, start) else self.escaped(letter, start)

    def character_class(self, start: int) -> None:
        self.accept("^")
        if self.peek() == "]":
            raise PatternError("this [...] is empty: write \\] for the character", start)
        while not self.accept("]"):
            item = self.at
            if not self.peek():
                raise PatternError("expected a ']' for this '['", start)
            first = self.class_item()
            if self.peek() != "-" or self.text[self.at + 1 : self.at + 2] in {"", "]"}:
                continue
            self.take()
            last = self.class_item()
            if first is None or last is None:
                raise PatternError("a range goes from a character to a character: write \\- for the character", item)
            if first > last:
                raise PatternError("the first character of this range comes after the last one", item)


def check_pattern(text: str) -> None:
    """Raise PatternError for the first mistake in the pattern."""
    _Pattern(text).check()


__all__ = ["PatternError", "check_pattern"]
