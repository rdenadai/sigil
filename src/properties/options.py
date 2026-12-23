"""The command-line options of property tests, for `sigil test` and `sigilc --test`."""

from __future__ import annotations

import secrets
from argparse import ArgumentParser, ArgumentTypeError, Namespace
from collections.abc import Callable

from src.properties.runner import DEFAULT_CASES, DEFAULT_SHRINKS, PropertySettings


def _whole_number(low: int, high: int) -> Callable[[str], int]:
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            value = low - 1
        if not low <= value <= high:
            raise ArgumentTypeError(f"expected a whole number from {low} to {high}, got '{text}'")
        return value

    return parse


def add_property_arguments(parser: ArgumentParser) -> None:
    parser.add_argument(
        "--cases",
        type=_whole_number(1, 10**9),
        metavar="N",
        help=f"Cases for each test with parameters (default: {DEFAULT_CASES})",
    )
    parser.add_argument(
        "--seed", type=_whole_number(0, 2**64 - 1), metavar="S", help="Seed of the generated values (default: random)"
    )
    parser.add_argument(
        "--max-shrinks",
        type=_whole_number(0, 10**9),
        metavar="N",
        help=f"Attempts to make a counterexample simpler (default: {DEFAULT_SHRINKS})",
    )


def property_settings(args: Namespace) -> PropertySettings:
    return PropertySettings(
        seed=secrets.randbits(64) if args.seed is None else args.seed,
        cases=DEFAULT_CASES if args.cases is None else args.cases,
        max_shrinks=DEFAULT_SHRINKS if args.max_shrinks is None else args.max_shrinks,
        replay_saved=args.seed is None,
    )


__all__ = ["add_property_arguments", "property_settings"]
