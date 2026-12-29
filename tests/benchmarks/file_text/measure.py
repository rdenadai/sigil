"""Validate text I/O, then report one JSON record per workload and build. See README.md."""

import argparse
import json
import os
import random
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import measured, positive  # noqa: E402

MODES = ("write", "stream-write", "read", "stream-read")


def reference(size, final):
    text = "".join(f"{i} café\0🦊\n" for i in range(size))
    checksum = 0
    for c in text:
        checksum = (checksum * 31 + ord(c)) % 1000000007
    return (text if final else text[:-1]).encode(), checksum


def check(mode, output, path, content, checksum):
    actual, phase, total = map(int, output.split())
    if mode.endswith("write"):
        if path.read_bytes() != content:
            raise ValueError(f"{mode} wrote unexpected bytes")
    elif actual != checksum:
        raise ValueError(f"{mode} expected {checksum}, got {actual}")
    if not 0 <= phase <= total:
        raise ValueError(f"{mode} invalid clock readings")
    return phase, total - phase


def controls(binary, folder):
    path = folder / "control"
    for size, final in [(0, False), (1, True), (7, False), (5000, True)]:
        content, checksum = reference(size, final)
        for mode in MODES:
            command = [binary, mode, path, str(size), "yes" if final else "no"]
            output = subprocess.check_output(command, timeout=30)
            check(mode, output, path, content, checksum)

    def failure(mode, target, kind, stdout=b""):
        result = subprocess.run([binary, mode, target, "3", "yes"], capture_output=True, timeout=30)
        if result.returncode != 1 or result.stdout != stdout or f"[{kind}]".encode() not in result.stderr:
            raise ValueError(result)

    path.write_bytes(b"ok\n\xff")
    for mode in ("read", "stream-read"):
        failure(mode, folder / "missing", "NotFound")
        failure(mode, path, "InvalidData")
    path.write_bytes(b"abc")
    failure("partial", path, "InvalidData", b"3\n")
    if Path("/dev/full").is_char_device():
        for mode in ("write", "stream-write"):
            failure(mode, "/dev/full", "NoSpace")


def observe(command, folder, probe, trace, content, checksum):
    # Trace and interpose separately, never during timed runs.
    counts = {}
    mode, path = command[1:3]
    if probe:
        result = subprocess.run(command, env=dict(os.environ, LD_PRELOAD=str(probe)), capture_output=True, check=True)
        check(mode, result.stdout, path, content, checksum)
        counts["allocation_calls"] = int(result.stderr)
    if trace:
        log = folder / "calls"
        args = ["strace", "-c", "-e", "read,write,openat,close", "-o", log, *command]
        output = subprocess.check_output(args, env=dict(os.environ, LC_ALL="C"))
        check(mode, output, path, content, checksum)
        for line in log.read_text().splitlines():
            fields = line.split()
            if fields and fields[-1] in {"read", "write", "openat", "close"}:
                counts[fields[-1]] = int(fields[3])
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path)
    parser.add_argument("--size", type=positive, default=100000)
    parser.add_argument("--pairs", type=positive, default=10)
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--trace", action="store_true", help="measure syscall counts with strace")
    args = parser.parse_args()
    binaries = [p.resolve(strict=True) for p in args.binaries]
    probe = args.probe.resolve(strict=True) if args.probe else None
    content, checksum = reference(args.size, True)
    order = random.Random(699)
    with TemporaryDirectory() as scratch:
        folder = Path(scratch)
        for binary in binaries:
            controls(binary, folder)
        data, output, rss = folder / "data", folder / "stdout", folder / "rss"
        data.write_bytes(content)
        cases = [(m, "overwrite" if m.endswith("write") else "warm") for m in MODES]
        cases.extend((mode, "eviction-requested") for mode in ("read", "stream-read"))
        for mode, cache in cases:
            samples = {binary: [] for binary in binaries}
            for trial in range(args.pairs + 1):
                for binary in order.sample(binaries, len(binaries)):
                    command = [str(binary), mode, data, str(args.size), "yes"]
                    if cache == "warm":
                        data.read_bytes()
                    elif cache == "eviction-requested":
                        with data.open("rb") as file:
                            os.fsync(file.fileno())
                            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
                    timed = ["/usr/bin/time", "-o", str(rss), "-f", "%M", *map(str, command)]
                    sample = measured(timed, folder, output)
                    first, second = check(mode, output.read_bytes(), data, content, checksum)
                    if trial:
                        samples[binary].append(
                            dict(
                                cpu_ms=sample["cpu_s"] * 1000,
                                wall_ms=sample["wall_s"] * 1000,
                                rss_kib=int(rss.read_text()),
                                first_ms=first / 1e6,
                                second_ms=second / 1e6,
                            )
                        )
            for binary, rows in samples.items():
                command = [binary, mode, data, str(args.size), "yes"]
                counters = (
                    observe(command, folder, probe, args.trace, content, checksum)
                    if cache != "eviction-requested"
                    else {}
                )
                medians = {key: round(median(row[key] for row in rows), 3) for key in rows[0]}
                print(
                    json.dumps(
                        dict(
                            binary=str(binary),
                            mode=mode,
                            cache=cache,
                            bytes=len(content),
                            checksum=checksum,
                            counters=counters,
                            medians=medians,
                            samples=rows,
                        )
                    ),
                    flush=True,
                )


if __name__ == "__main__":
    main()
