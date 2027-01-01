"""Time and peak memory of `+`, `sum`, and `matmul` for byte and int32 matrices (SEP-059).

Usage, from the root of the repository: python tests/benchmarks/byte_matrix/measure.py path/to/sigil
"""

import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

PROGRAM = Path(__file__).with_name("byte_matrix.sl")
# The sum of the int32 matrix, 3 in each element, must fit in int32.
CASES = (("add", 4096, 20), ("sum", 4096, 20), ("matmul", 512, 5))
SAMPLES = 5


def sample(binary: Path, *arguments: object) -> tuple[float, int]:
    """Return the seconds of the operation and the peak memory of the process in KiB."""
    run = subprocess.run(
        ["/usr/bin/time", "-f", "%M", str(binary), *map(str, arguments)], capture_output=True, text=True, check=True
    )
    return int(run.stdout.split()[0]) / 1e9, int(run.stderr.split()[-1])


def main() -> None:
    compiler = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        for label, options in (("normal", []), ("optimized", ["--optimize"])):
            build = Path(folder, label)
            subprocess.run([compiler, "build", "--build-dir", build, *options, PROGRAM], check=True)
            for operation, side, rounds in CASES:
                for kind in ("byte", "int32"):
                    found = [sample(build / "byte_matrix", kind, operation, side, rounds) for _ in range(SAMPLES)]
                    seconds = statistics.median(time for time, _ in found)
                    memory = max(memory for _, memory in found)
                    print(f"{label} {operation} {kind}: {seconds:.3f} s, {memory / 1024:.0f} MiB", flush=True)


if __name__ == "__main__":
    main()
