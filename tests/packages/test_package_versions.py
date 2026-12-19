"""Version ranges of `[dependencies]` and the `vX.Y.Z` tags they match."""

from __future__ import annotations

import pytest

from src.packages.version import parse_range, parse_version, tag_version


# docs/examples/02-intermediate/21-packages/main.sl: version ranges of git dependencies.
@pytest.mark.parametrize(
    ("text", "inside", "outside"),
    [
        ("1.2.0", ["1.2.0"], ["1.2.1", "1.1.9"]),
        ("=1.2.0", ["1.2.0"], ["1.2.1"]),
        ("=1.2", ["1.2.0", "1.2.9"], ["1.3.0"]),
        ("^1.2.0", ["1.2.0", "1.9.9"], ["2.0.0", "1.1.9"]),
        ("^0.2.3", ["0.2.3", "0.2.9"], ["0.3.0", "0.2.2"]),
        ("^0.0.3", ["0.0.3"], ["0.0.4"]),
        ("~1.2.0", ["1.2.0", "1.2.9"], ["1.3.0"]),
        ("~1", ["1.0.0", "1.9.0"], ["2.0.0"]),
        (">=1.0,<2.0", ["1.0.0", "1.9.9"], ["0.9.9", "2.0.0"]),
        ("> 1.0.0, <= 1.5.0", ["1.0.1", "1.5.0"], ["1.0.0", "1.5.1"]),
        (">1.2", ["1.3.0", "2.0.0"], ["1.2.0", "1.2.9"]),
        (">1", ["2.0.0"], ["1.9.9"]),
        ("<=1.2", ["1.2.0", "1.2.9"], ["1.3.0"]),
        ("<=1", ["1.9.9"], ["2.0.0"]),
        ("<1.2", ["1.1.9"], ["1.2.0"]),
        (">=1.2", ["1.2.0"], ["1.1.9"]),
        ("*", ["0.0.0", "9.9.9"], []),
    ],
)
def test_range_membership(text: str, inside: list[str], outside: list[str]) -> None:
    allowed = parse_range(text)
    for version in inside:
        assert parse_version(version) in allowed, version
    for version in outside:
        assert parse_version(version) not in allowed, version


@pytest.mark.parametrize("text", ["", "abc", "^", "1.2.3.4", ">=x", "01.2.0", "1.2.0-rc1"])
def test_invalid_range_is_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="invalid version range"):
        parse_range(text)


def test_only_plain_release_tags_have_a_version() -> None:
    assert tag_version("v1.2.0") == (1, 2, 0)
    assert tag_version("1.2.0") is None
    assert tag_version("v1.2.0-rc1") is None
    assert tag_version("v1.2") is None
