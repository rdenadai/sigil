"""Measure a Sigil HTTP server under keep-alive load, Sigil against Sigil. See README.md.

python tests/benchmarks/keepalive/measure.py --flag=--optimize --output new.json
python tests/benchmarks/keepalive/measure.py json --flag=--optimize --old-compiler ../main
"""

from __future__ import annotations

import json
import os
import random
import select
import shlex
import shutil
import subprocess
import sys
import time
from argparse import ArgumentParser, Namespace
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from keepalive.load import MIXES, Client  # noqa: E402
from run import ROOT, measured, metadata, paired_verdict, positive  # noqa: E402

SCHEMA = "sigil.benchmark-keepalive/1"
ROUTER = ROOT / "docs/examples/04-expert/34-web-service/router.sl"
START_SECONDS = 30
# Each measure with its unit. Less is better in all of them, so `paired_verdict` can judge them.
MEASURES = {
    "cpu_us": "server CPU us/request",
    "wall_us": "wall us/request",
    "p50_ms": "p50 ms",
    "p95_ms": "p95 ms",
    "p99_ms": "p99 ms",
    "rss_mib": "RSS MiB",
    "peak_rss_mib": "peak RSS MiB",
}


def sources(folder: Path) -> Path:
    """Put the server and the router of the web service example into one folder, and give the path of the server."""
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROUTER, folder / "router.sl")
    return Path(shutil.copy(HERE / "server.sl", folder / "server.sl"))


def build(compiler: Path, flags: list[str], folder: Path) -> Path:
    source = sources(folder / "source")
    command = [sys.executable, "-m", "src.main", str(source), "--build-dir", str(folder / "build"), *flags]
    done = subprocess.run(command, cwd=compiler, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(f"{' '.join(command)}\n{done.stdout}{done.stderr}")
    return folder / "build/server"


@contextmanager
def serving(binary: Path, mode: str, cpus: set[int] | None) -> Iterator[tuple[int, int]]:
    """Run the server, and give its port and process id. It has to end with status 0 after SIGTERM."""
    with TemporaryDirectory(prefix="sigil-server-") as folder:
        port_file, errors = Path(folder, "port"), Path(folder, "errors")
        with errors.open("wb") as log:
            process = subprocess.Popen([binary, mode, port_file], stdout=subprocess.DEVNULL, stderr=log)
        try:
            if cpus:
                os.sched_setaffinity(process.pid, cpus)
            yield _port(process, port_file, errors), process.pid
            process.terminate()
            if process.wait(START_SECONDS) != 0:
                raise SystemExit(f"the server ended with status {process.returncode}\n{errors.read_text()}")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def _port(process: subprocess.Popen[bytes], port_file: Path, errors: Path) -> int:
    end = time.monotonic() + START_SECONDS
    while time.monotonic() < end and process.poll() is None:
        if port_file.is_file() and (text := port_file.read_text()).endswith("\n"):
            return int(text)
        select.select([], [], [], 0.01)
    raise SystemExit(f"the server did not start\n{errors.read_text()}")


def cpu_seconds(pid: int) -> float:
    """The CPU time of all threads of a process. `schedstat` has nanoseconds; `stat` only has clock ticks."""
    try:
        return sum(int(path.read_text().split()[0]) for path in Path(f"/proc/{pid}/task").glob("*/schedstat")) / 1e9
    except OSError:
        fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def memory_mib(pid: int) -> tuple[float, float]:
    """The resident memory of a process now, and its largest so far."""
    status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
    return int(status["VmRSS"].split()[0]) / 1024, int(status["VmHWM"].split()[0]) / 1024


def placement() -> tuple[set[int], set[int]] | None:
    """One CPU for the server, and for the client all others but the sibling threads of that core."""
    cpus = os.sched_getaffinity(0)
    server = max(cpus)
    try:
        text = Path(f"/sys/devices/system/cpu/cpu{server}/topology/thread_siblings_list").read_text()
    except OSError:
        text = str(server)
    siblings = set()
    for part in text.strip().split(","):
        first, _, last = part.partition("-")
        siblings.update(range(int(first), int(last or first) + 1))
    client = cpus - siblings - {server}
    return ({server}, client) if client else None


def percentile(ordered: list[int], share: float) -> float:
    """The nearest-rank percentile of sorted nanoseconds, in milliseconds."""
    return ordered[max(0, ceil(share * len(ordered)) - 1)] / 1e6 if ordered else float("nan")


def sample(binary: Path, mode: str, args: Namespace, cpus: tuple[set[int], set[int]] | None) -> dict[str, Any]:
    """One new server: connect, warm up, and measure the requests."""
    with serving(binary, mode, cpus[0] if cpus else None) as (port, pid):
        client = Client(port, args.connections, MIXES[mode])
        try:
            warmup = client.run(args.warmup)
            if warmup.errors:
                raise SystemExit(f"{mode}: errors in the warm-up: {dict(warmup.problems)}")
            before, own = cpu_seconds(pid), time.process_time()
            result = client.run(args.requests)
            spent, own = cpu_seconds(pid) - before, time.process_time() - own
            rss, peak = memory_mib(pid)
        finally:
            client.close()
    good = result.requests - result.errors
    ordered = sorted(result.latencies)
    return {
        "requests": result.requests,
        "errors": result.errors,
        "problems": dict(result.problems),
        "cpu_us": 1e6 * spent / good if good else float("nan"),
        "wall_us": 1e6 * result.seconds / good if good else float("nan"),
        "throughput": good / result.seconds,
        "p50_ms": percentile(ordered, 0.50),
        "p95_ms": percentile(ordered, 0.95),
        "p99_ms": percentile(ordered, 0.99),
        "rss_mib": rss,
        "peak_rss_mib": peak,
        # Near 1.0, the client is the limit, and throughput and latency say little about the server.
        "client_busy": own / result.seconds,
        "server_busy": spent / result.seconds,
    }


def about_side(compiler: Path, flags: list[str], floor: float) -> dict[str, Any]:
    """The metadata of run.py, and the flags that the compiler gives the C runtime."""
    command = [sys.executable, "-c", "from src.runtime_sources import OPTIMIZED_RUNTIME; print(*OPTIMIZED_RUNTIME)"]
    done = subprocess.run(command, cwd=compiler, capture_output=True, text=True, check=True)
    runtime = done.stdout.split() if "--optimize" in flags else []
    return {**metadata(compiler, flags, floor), "runtime_cflags": runtime}


def measure(args: Namespace, sides: list[tuple[Path, list[str]]], folder: Path) -> dict[str, Any]:
    binaries = [build(compiler, flags, folder / str(number)) for number, (compiler, flags) in enumerate(sides)]
    floor = measured(["true"], folder, folder / "true.txt")["peak_bytes"]
    about = [about_side(compiler, flags, floor) for compiler, flags in sides]
    cpus = None if args.no_pin else placement()
    own = os.sched_getaffinity(0)
    found: dict[str, list[list[dict[str, Any]]]] = {mode: [[] for _ in sides] for mode in args.modes}
    order = random.Random(701)
    loads = [os.getloadavg()[0]]
    try:
        if cpus:
            os.sched_setaffinity(0, cpus[1])
        for number in range(args.pairs):
            for mode in order.sample(args.modes, len(args.modes)):
                # The samples of a pair follow each other, so both meet the same machine.
                for side in order.sample(range(len(sides)), len(sides)):
                    found[mode][side].append(sample(binaries[side], mode, args, cpus))
            loads.append(os.getloadavg()[0])
            print(f"round {number + 1} of {args.pairs}, load {loads[-1]:.1f}", file=sys.stderr)
    finally:
        os.sched_setaffinity(0, own)
    return {
        "schema": SCHEMA,
        "metadata": about,
        "load": [round(load, 2) for load in loads],
        "settings": {
            "connections": args.connections,
            "requests": args.requests,
            "warmup": args.warmup,
            "server_cpus": sorted(cpus[0]) if cpus else None,
            "client_cpus": sorted(cpus[1]) if cpus else None,
        },
        "mixes": {mode: _described(mode) for mode in args.modes},
        "samples": found,
    }


def _described(mode: str) -> dict[str, int]:
    """How often each request and its status is in one cycle of the mix."""
    return dict(Counter(f"{each.method} {each.target} {each.status}" for each in MIXES[mode]))


def show(report: dict[str, Any]) -> None:
    """Print the settings, the median of each measure of each side, and the verdict of the pairs."""
    for about in report["metadata"]:
        flags = " ".join(about["flags"]) or "no flags"
        print(f"{about['commit'][:12]} {flags}, runtime cflags {' '.join(about['runtime_cflags']) or 'none'}")
    settings = report["settings"]
    print(f"{about['llvm']} on {about['cpu']}, load {median(report['load']):.1f}")
    print(", ".join(f"{key} {value}" for key, value in settings.items()))
    for mode, sides in report["samples"].items():
        mix = ", ".join(f"{count}x {name}" for name, count in report["mixes"][mode].items())
        print(f"\n{mode}: {mix}")
        for label, side in zip(("old: ", "new: ") if len(sides) == 2 else ("",), sides, strict=True):
            errors = sum(each["errors"] for each in side)
            requests = sum(each["requests"] for each in side)
            values = [f"errors {errors}/{requests} ({errors / requests:.3%})"]
            values += [f"{label} {median(each[key] for each in side):.3g}" for key, label in MEASURES.items()]
            values += [f"req/s {median(each['throughput'] for each in side):.0f}"]
            values += [f"{key} {median(each[key] for each in side):.0%}" for key in ("server_busy", "client_busy")]
            print(f"  {label}" + ", ".join(values))
            for text, count in sum((Counter(each["problems"]) for each in side), Counter()).most_common(3):
                print(f"    {count}x {text}")
        if len(sides) == 2 and len(sides[0]) > 1:
            words = []
            for key, label in MEASURES.items():
                ratio, word = paired_verdict(*([each[key] for each in side] for side in sides))
                words.append(f"{label} {ratio:.2f} {word}")
            print("  new / old: " + ", ".join(words))


def main() -> None:
    parser = ArgumentParser(description="Measure the keep-alive server workload.")
    parser.add_argument("modes", nargs="*", metavar="mode", help=f"default: all of {', '.join(MIXES)}")
    parser.add_argument("--pairs", type=positive, default=10, help="samples of each side (default: 10)")
    parser.add_argument("--connections", type=positive, default=16, help="keep-alive connections (default: 16)")
    parser.add_argument("--requests", type=positive, default=20000, help="measured requests of a sample")
    parser.add_argument("--warmup", type=positive, default=2000, help="requests before the measured ones")
    parser.add_argument("--no-pin", action="store_true", help="do not give the server and the client their own CPUs")
    parser.add_argument("--output", type=Path, help="write the samples and the metadata to this JSON file")
    parser.add_argument("--flag", action="append", default=[], help="a compiler flag, as --flag=--optimize; repeatable")
    parser.add_argument("--compiler", type=Path, default=ROOT, help="the checkout whose compiler to measure")
    parser.add_argument("--old-compiler", type=Path, help="also measure this checkout, in turns, and compare")
    parser.add_argument("--old-flags", type=shlex.split, help='also measure these flags; "" for no flags')
    args = parser.parse_args()
    if unknown := set(args.modes) - set(MIXES):
        parser.error(f"unknown mode: {', '.join(sorted(unknown))}")
    args.modes = args.modes or list(MIXES)
    if not sys.platform.startswith("linux"):
        parser.error("this workload reads /proc and needs Linux")
    sides = [(args.compiler.resolve(), args.flag)]
    if args.old_compiler is not None or args.old_flags is not None:
        old_flags = args.flag if args.old_flags is None else args.old_flags
        sides.insert(0, ((args.old_compiler or args.compiler).resolve(), old_flags))
    with TemporaryDirectory(prefix="sigil-bench-") as folder:
        report = measure(args, sides, Path(folder))
    if args.output:
        args.output.write_text(json.dumps(report, indent=1) + "\n")
    show(report)
    if any(each["errors"] for sides_of in report["samples"].values() for side in sides_of for each in side):
        raise SystemExit("some requests failed")


if __name__ == "__main__":
    main()
