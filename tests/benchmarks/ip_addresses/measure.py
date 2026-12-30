"""Check and time `std.network.ip` in normal and optimized builds. See README.md."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))

from run import measured  # noqa: E402

# Arguments of work.sl, and what it has to print
CASES = {
    "canonical": (("canonical", "300000"), 3_720_000),
    "malformed": (("malformed", "300000"), 1_620_000),
    "lookups": (("lookups", "2000000"), 300_000),
    "reference": (("reference", "2000000"), 300_000),
    "hosts ::/1": (("::/1", "1000"), 1000),
    "hosts ::/0": (("::/0", "1000"), 1000),
    "hosts ::/0, many": (("::/0", "1000000"), 1_000_000),
}


def main() -> None:
    with TemporaryDirectory() as directory:
        output = Path(directory) / "output"
        for build, flags in (("normal", []), ("optimized", ["--optimize"])):
            folder = Path(directory) / build
            compile_it = [sys.executable, "-m", "src.main", str(HERE / "work.sl"), "--build-dir", str(folder), *flags]
            subprocess.run(compile_it, cwd=ROOT, check=True, capture_output=True)
            for case, (arguments, expected) in CASES.items():
                for trial in range(6):
                    sample = measured([str(folder / "work"), *arguments], Path(directory), output)
                    if output.read_text() != f"{expected}\n":
                        raise SystemExit(f"{build}, {case}: expected {expected}, got {output.read_text()!r}")
                    if trial:
                        print(json.dumps(dict(case=case, build=build, trial=trial, **sample)))


if __name__ == "__main__":
    main()
