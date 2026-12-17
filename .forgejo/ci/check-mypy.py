import argparse
import json
import subprocess
import sys
from collections import Counter
from itertools import groupby
from pathlib import Path

BASELINE = Path(__file__).with_name("mypy-baseline.jsonl")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check mypy diagnostics against the reviewed baseline.")
    parser.add_argument("--write-baseline", action="store_true", help="Replace the baseline with current diagnostics.")
    args = parser.parse_args()

    result = subprocess.run(
        [sys.executable, "-m", "mypy", "--no-incremental", "--output=json", "src"],
        capture_output=True,
        text=True,
    )
    if result.returncode not in (0, 1) or result.stderr:
        print(f"mypy failed (exit {result.returncode}).", file=sys.stderr)
        sys.stderr.write(result.stderr)
        sys.stderr.write(result.stdout)
        return result.returncode if result.returncode > 1 else 1

    errors: Counter[tuple[str, str, str]] = Counter()
    try:
        for line in result.stdout.strip().splitlines():
            diagnostic = json.loads(line)
            match diagnostic["severity"]:
                case "error":
                    code = diagnostic["code"] or "uncoded"
                    errors[diagnostic["file"], code, diagnostic["message"]] += 1
                case "note":
                    pass
                case severity:
                    raise ValueError(f"unexpected diagnostic severity: {severity!r}")
        if bool(errors) != (result.returncode == 1):
            raise ValueError("exit status does not match the reported diagnostics")
    except (KeyError, TypeError, ValueError) as error:
        print(f"Invalid mypy output: {error}", file=sys.stderr)
        sys.stderr.write(result.stdout)
        return 1

    if args.write_baseline:
        with BASELINE.open("w", encoding="utf-8") as baseline_file:
            for (file, code), entries in groupby(sorted(errors.items()), key=lambda entry: entry[0][:2]):
                messages = [(message, count) for (_, _, message), count in entries]
                baseline_file.write(json.dumps([file, code, messages]) + "\n")
        print(f"Recorded {errors.total()} mypy errors in {BASELINE.name}.")
        return 0

    baseline: Counter[tuple[str, str, str]] = Counter()
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        file, code, messages = json.loads(line)
        for message, count in messages:
            baseline[file, code, message] = count

    new_errors = errors - baseline
    if new_errors:
        for (file, code, message), count in sorted(new_errors.items()):
            print(f"{file}: [{code}] {message} ({count} new)", file=sys.stderr)
        return 1

    print(f"No mypy regressions ({errors.total()} existing errors; baseline: {baseline.total()}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
