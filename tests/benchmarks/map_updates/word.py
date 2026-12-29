"""Benchmark-only specialization of the exact word_count workload from #685."""

import argparse
import hashlib
import json
import random
import re
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2])]
from models import word_count  # noqa: E402
from run import measured, positive  # noqa: E402
from src.cli.toolchain import link_command  # noqa: E402
from src.runtime_sources import RuntimeParts  # noqa: E402


def specialize(ir):
    # Only this pair touches the plain integer counts. Leave the overflow branch in place.
    get = "call i8 @sigil_map_get(ptr %map, ptr nonnull %map_get_key, ptr nonnull %map_get_value)"
    put = "%map_set_status = call i8 @sigil_map_set(ptr %map, ptr nonnull %map_set_key, ptr nonnull %map_set_value)"
    if ir.count(get) != 1 or ir.count(put) != 1 or ir.index(get) >= ir.index(put):
        raise SystemExit("Review the new word_count IR before specializing")
    result = re.search(r"^  (%[.a-zA-Z_0-9]+) = " + re.escape(get) + "$", ir, re.MULTILINE)
    if not result:
        raise SystemExit("Expected a named i8 lookup result")
    ir = ir.replace(get, get.replace("sigil_map_get", "count_word"))
    return ir.replace(put, f"%map_set_status = add i8 {result[1]}, 0") + "\ndeclare i8 @count_word(ptr, ptr, ptr)\n"


def build(folder):
    source = HERE.parent / "programs/word_count.sl"
    if (
        hashlib.sha256(source.read_bytes()).hexdigest()
        != "23b367ec66cd1f05eb5708100873c1d256f0649c54c993dc3ac5a3098ba50c1c"
    ):
        raise SystemExit("Review the changed workload before specializing")
    subprocess.run([sys.executable, "-m", "src.main", source, "--optimize", "--build-dir", folder], check=True)
    ir = specialize((folder / "word_count_opt.ll").read_text())
    subprocess.run(["llc", "-filetype=obj", "-o", folder / "single.o", "-"], input=ir, text=True, check=True)
    sources, flags, libs = RuntimeParts(environment=True, optimize=True).sources("cc")
    sources = [str(HERE / "probe.c") if Path(s).name == "maps.c" else s for s in sources]
    flags += ["-Isrc/runtime", "-DWORD_COUNT", "-ffunction-sections", "-fdata-sections"]
    # Link both variants against precisely the same runtime objects.
    subprocess.run(["cc", *flags, "-r", *sources, "-o", folder / "runtime.o"], check=True)
    for name in ("word_count", "single"):
        command = link_command("cc", [str(folder / f"{name}.o"), str(folder / "runtime.o")], str(folder / name), libs)
        subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=positive, default=300000)
    parser.add_argument("--pairs", type=positive, default=10)
    options = parser.parse_args()
    order = random.Random(685)
    expected = word_count(options.size) + "\n"
    with TemporaryDirectory() as scratch:
        folder = Path(scratch)
        build(folder)
        output = folder / "output"
        times = {"word_count": [], "single": []}
        for trial in range(options.pairs + 1):
            for name in order.sample(list(times), 2):
                sample = measured([str(folder / name), str(options.size)], folder, output)
                if output.read_text() != expected:
                    raise SystemExit(f"{name} differs from model")
                if trial:
                    times[name].append(sample)
        ratio = median(a["cpu_s"] / b["cpu_s"] for a, b in zip(*times.values(), strict=True))
        print(json.dumps(dict(size=options.size, times=times, speedup=ratio)))


if __name__ == "__main__":
    main()
