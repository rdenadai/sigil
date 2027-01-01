"""Check and time two or more builds of trim.sl. See README.md."""

import json
import sys
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run import measured  # noqa: E402

CASES = {
    "unchanged": (500_000, "order_831"),
    "left": (150_000, " " + "a" * 256),
    "right": (150_000, "a" * 256 + " "),
    "short": (400_000, " 37 "),
    "unicode": (100_000, "\u3000" + "é😀" * 64 + "\u00a0"),
    "spaces": (40_000, " " * 128),
    "unicode_spaces": (40_000, "\u2003" * 128),
}


def main() -> None:
    builds = [str(Path(path).resolve()) for path in sys.argv[1:]]
    if len(builds) < 2:
        raise SystemExit("Usage: python measure.py BEFORE AFTER [OTHER ...]")
    random = Random(689)
    with TemporaryDirectory() as directory:
        output = Path(directory) / "output"
        for case, (rounds, text) in CASES.items():
            expected = rounds * sum(len(part) for part in (text.strip(), text.lstrip(), text.rstrip()))
            for trial in range(8):
                random.shuffle(builds)
                for build in builds:
                    sample = measured([build, str(rounds), text], Path(directory), output)
                    if output.read_text() != f"{expected}\n":
                        raise SystemExit(f"{build}, {case}: expected {expected}, got {output.read_text()!r}")
                    if trial:
                        print(json.dumps(dict(case=case, trial=trial, build=build, **sample)))


if __name__ == "__main__":
    main()
