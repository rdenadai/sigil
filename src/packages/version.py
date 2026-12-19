"""Semantic versions and the version ranges of `[dependencies]`: `1.2.0`, `=1.2.0`, `^1.2`, `~1.2`, `>=1.0,<2.0`, `*`."""

from __future__ import annotations

import operator
import re
from dataclasses import dataclass

Version = tuple[int, int, int]

_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_PARTIAL = re.compile(r"(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*))?(?:\.(0|[1-9][0-9]*))?")
_COMPARATOR = re.compile(r"(>=|<=|>|<|=|\^|~)?\s*(.+)")
_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_CHECKS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt, "=": operator.eq}


def parse_version(text: str) -> Version | None:
    """Return `X.Y.Z` as a tuple, or None when `text` is not a plain release version."""
    match = _VERSION.fullmatch(text)
    return None if match is None else (int(match[1]), int(match[2]), int(match[3]))


def tag_version(tag: str) -> Version | None:
    """Return the version of a `vX.Y.Z` tag; pre-release and other tags have none."""
    match = _TAG.fullmatch(tag)
    return None if match is None else (int(match[1]), int(match[2]), int(match[3]))


def format_version(version: Version) -> str:
    return ".".join(map(str, version))


@dataclass(frozen=True, slots=True)
class VersionRange:
    """A set of half-open bounds: every bound must hold."""

    text: str
    bounds: tuple[tuple[str, Version], ...]

    def __contains__(self, version: Version) -> bool:
        return all(_CHECKS[comparison](version, bound) for comparison, bound in self.bounds)


def parse_range(text: str) -> VersionRange:
    """Parse a version range; a bare version is exact. Raise ValueError when `text` is not one."""
    if text.strip() == "*":
        return VersionRange(text, ())
    bounds: list[tuple[str, Version]] = []
    for part in text.split(","):
        match = _COMPARATOR.fullmatch(part.strip())
        partial = _PARTIAL.fullmatch(match[2].strip()) if match else None
        if match is None or partial is None:
            raise ValueError(f"invalid version range '{text}'")
        given = [int(number) for number in partial.groups() if number is not None]
        bounds.extend(_bounds(match[1] or "=", given))
    return VersionRange(text, tuple(bounds))


def _bounds(comparison: str, given: list[int]) -> list[tuple[str, Version]]:
    major, minor, patch = (given + [0, 0])[:3]
    low = (major, minor, patch)
    if comparison in {"^", "~", "="}:
        if comparison == "^":
            # The first non-zero part given may not change: ^1.2 < 2.0.0, ^0.2 < 0.3.0, ^0.0.3 < 0.0.4.
            position = next((index for index, number in enumerate(given) if number != 0), len(given) - 1)
        elif comparison == "~":
            position = min(1, len(given) - 1)
        else:
            position = len(given) - 1
        if comparison == "=" and len(given) == 3:
            return [("=", low)]
        return [(">=", low), ("<", _next(low, position))]
    if comparison in {">", "<="} and len(given) < 3:
        # As in cargo, a partial version is the whole range it names: >1.2 is >=1.3.0, <=1.2 is <1.3.0.
        return [(">=" if comparison == ">" else "<", _next(low, len(given) - 1))]
    return [(comparison, low)]


def _next(version: Version, position: int) -> Version:
    """The first version after every version that agrees with `version` up to `position`."""
    high = [*version[:position], version[position] + 1, 0, 0][:3]
    return (high[0], high[1], high[2])
