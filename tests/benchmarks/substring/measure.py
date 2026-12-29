"""Check and measure substring queries on two or more compiled builds."""

import json
import sys
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import measured  # noqa: E402


def cases():
    for name, count, text, query in (
        ("single", 1_800_000, "order_831", "z"),
        ("late", 80_000, "a" * 510 + "bc", "aabc"),
        ("suffix", 80_000, "a" * 512, "aaaaab"),
        ("alternating", 80_000, "ab" * 256, "axy"),
        ("middle", 80_000, "a" * 512, "aaxaa"),
        ("shifted", 80_000, "z" + "a" * 511, "aaxaa"),
        ("immediate", 4_000_000, "a" * 512, "aaaa"),
    ):
        found = query in text
        yield name, ["search", str(count), text, query], f"{count * found}\n{str(found).lower()}\n"
    for query in ("denied", "messages", "[trace]"):
        total = 0
        for i in range(1024):
            what = "denied" if i % 8 == 0 else "accepted"
            item = f"2026-07-22 14:22:36 [trace] usuário={i} /v1/messages {what}"
            if query in item:
                total += len(item)
        yield query, ["events", "1000", query], f"{1000 * total}\n"


def main() -> None:
    builds = [Path(path).resolve() for path in sys.argv[1:]]
    if len(builds) < 2:
        raise SystemExit("Usage: python measure.py BEFORE AFTER [OTHER ...]")
    random = Random(690)
    with TemporaryDirectory() as folder:
        scratch = Path(folder)
        output = scratch / "output"
        for case, (program, *args), expected in cases():
            for trial in range(11):
                random.shuffle(builds)
                for build in builds:
                    sample = measured([str(build / program), *args], scratch, output)
                    if output.read_text() != expected:
                        raise SystemExit(f"{case}, {build}: expected {expected!r}, got {output.read_text()!r}")
                    if trial:
                        print(json.dumps(dict(case=case, trial=trial, build=str(build), **sample)), flush=True)


if __name__ == "__main__":
    main()
